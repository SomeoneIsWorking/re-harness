#include "recorder.hpp"

#include <algorithm>
#include <format>
#include <utility>

namespace frame_cost {

std::string Work::name() const {
    const std::string where = place == 0 ? "" : std::format("{:02} ", place);
    switch (kind) {
    case Kind::Between:
        return "between passes";
    case Kind::Waiting:
        return "waiting";
    case Kind::Untimed:
        return "untimed";
    case Kind::Compute:
        return std::format("{}compute {:016x}", where, shader);
    case Kind::Call:
        return std::format("call {}", call);
    case Kind::Pass:
        break;
    }
    return std::format("{}pass {}x{} layers {} colours {} format {} depth {}", where, width, height,
                       layers, colours, format, depth ? 1 : 0);
}

Recorder::Recorder(Settings settings, Calls calls, VkDevice device, Ticks ticks, Sensors sensors)
    : settings_{std::move(settings)}, calls_{calls}, device_{device}, ticks_{ticks},
      sensors_{std::move(sensors)},
      works_{Work{.kind = Work::Kind::Between}, Work{.kind = Work::Kind::Waiting},
             Work{.kind = Work::Kind::Untimed}},
      chunks_(chunkCount), out_{settings_.folder / "batches.jsonl", std::ofstream::app} {
    VkQueryPoolCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO;
    info.queryType = VK_QUERY_TYPE_TIMESTAMP;
    info.queryCount = chunkSize * chunkCount;
    if (calls_.createQueryPool(device_, &info, nullptr, &times_) != VK_SUCCESS) {
        return;
    }
    if (settings_.counts) {
        info.queryType = VK_QUERY_TYPE_PIPELINE_STATISTICS;
        // NOLINTNEXTLINE(bugprone-signed-bitwise): Vulkan's C flags.
        info.pipelineStatistics = VK_QUERY_PIPELINE_STATISTIC_INPUT_ASSEMBLY_PRIMITIVES_BIT |
                                  VK_QUERY_PIPELINE_STATISTIC_VERTEX_SHADER_INVOCATIONS_BIT |
                                  VK_QUERY_PIPELINE_STATISTIC_CLIPPING_INVOCATIONS_BIT |
                                  VK_QUERY_PIPELINE_STATISTIC_CLIPPING_PRIMITIVES_BIT |
                                  VK_QUERY_PIPELINE_STATISTIC_FRAGMENT_SHADER_INVOCATIONS_BIT;
        if (calls_.createQueryPool(device_, &info, nullptr, &counts_) != VK_SUCCESS) {
            counts_ = VK_NULL_HANDLE;
        }
    }
    for (std::uint32_t i = 0; i < chunkCount; ++i) {
        free_.push_back(i);
    }
    lastPresent_ = std::chrono::steady_clock::now();
}

Recorder::WorkId Recorder::idOf(const Work& work) {
    const std::scoped_lock lock{mutex_};
    const auto found = std::ranges::find(works_, work);
    if (found != works_.end()) {
        return static_cast<WorkId>(found - works_.begin());
    }
    works_.push_back(work);
    return static_cast<WorkId>(works_.size() - 1);
}

/// References into an unordered_map stay good while others are added; one command buffer is
/// recorded by one thread at a time.
Recorder::Commands& Recorder::of(VkCommandBuffer commands) {
    thread_local VkCommandBuffer nearest = VK_NULL_HANDLE;
    thread_local const Recorder* owner = nullptr;
    thread_local Commands* state = nullptr;
    if (nearest != commands || owner != this) {
        const std::scoped_lock lock{mutex_};
        state = &commands_[commands];
        nearest = commands;
        owner = this;
    }
    return *state;
}

void Recorder::begin(VkCommandBuffer commands) {
    Commands& state = of(commands);
    const std::scoped_lock lock{mutex_};
    // Recorded again without a submit.
    for (const std::uint32_t chunk : state.chunks) {
        free_.push_back(chunk);
    }
    state.chunks.clear();
    std::ranges::fill(state.tally, Tally{});
    state.work = between;
    state.changed = changed();
    state.counting = false;
}

bool Recorder::room(Commands& state) {
    if (!state.chunks.empty() && chunks_[state.chunks.back()].used < chunkSize) {
        return true;
    }
    std::uint32_t taken = 0;
    {
        const std::scoped_lock lock{mutex_};
        if (free_.empty()) {
            ++missed_;
            return false;
        }
        taken = free_.back();
        free_.pop_back();
    }
    chunks_[taken].used = 0;
    chunks_[taken].changed = state.changed;
    calls_.resetQueryPool(device_, times_, taken * chunkSize, chunkSize);
    if (counts_ != VK_NULL_HANDLE) {
        calls_.resetQueryPool(device_, counts_, taken * chunkSize, chunkSize);
    }
    state.chunks.push_back(taken);
    return true;
}

void Recorder::stamp(VkCommandBuffer commands, Commands& state, WorkId ended, bool counted) {
    const bool first = state.chunks.empty();
    if (!room(state)) {
        return;
    }
    const std::uint32_t index = state.chunks.back();
    Chunk& chunk = chunks_[index];
    chunk.ending[chunk.used] = first ? waiting : ended;
    chunk.counted[chunk.used] = counted;
    calls_.cmdWriteTimestamp(commands, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, times_,
                             index * chunkSize + chunk.used);
    ++chunk.used;
}

void Recorder::startWork(VkCommandBuffer commands, WorkId work) {
    Commands& state = of(commands);
    state.work = work;
    if (state.changed && settings_.untimed) {
        if (state.chunks.empty()) {
            stamp(commands, state, waiting, false);
        }
        return;
    }
    stamp(commands, state, between, false);
    if (counts_ != VK_NULL_HANDLE && works_[work].kind == Work::Kind::Pass && room(state)) {
        state.openCount = state.chunks.back() * chunkSize + chunks_[state.chunks.back()].used;
        state.counting = true;
        calls_.cmdBeginQuery(commands, counts_, state.openCount, 0);
    }
}

void Recorder::startPass(VkCommandBuffer commands, Work pass) {
    if (settings_.order) {
        pass.place = std::min(++passesBegun_, placesNamed);
    }
    startWork(commands, idOf(pass));
}

void Recorder::endWork(VkCommandBuffer commands) {
    Commands& state = of(commands);
    const WorkId ended = std::exchange(state.work, between);
    if (state.changed && settings_.untimed) {
        return;
    }
    const bool counted = std::exchange(state.counting, false);
    if (counted) {
        calls_.cmdEndQuery(commands, counts_, state.openCount);
    }
    stamp(commands, state, ended, counted);
}

void Recorder::end(VkCommandBuffer commands) {
    Commands& state = of(commands);
    if (!state.chunks.empty()) {
        stamp(commands, state, state.changed && settings_.untimed ? untimed : between, false);
    }
}

void Recorder::draws(VkCommandBuffer commands, std::uint64_t draws, std::uint64_t vertices) {
    Commands& state = of(commands);
    if (state.tally.size() <= state.work) {
        state.tally.resize(state.work + 1);
    }
    state.tally[state.work].draws += draws;
    state.tally[state.work].triangles += vertices / 3;
}

void Recorder::submitted(VkCommandBuffer commands) {
    Commands& state = of(commands);
    const std::scoped_lock lock{mutex_};
    for (const std::uint32_t chunk : state.chunks) {
        events_.push_back({.what = Event::What::Chunk, .chunk = chunk});
    }
    state.chunks.clear();
    for (WorkId work = 0; work < state.tally.size(); ++work) {
        if (state.tally[work].draws != 0) {
            events_.push_back({.what = Event::What::Draws,
                               .work = work,
                               .draws = std::exchange(state.tally[work].draws, 0),
                               .triangles = std::exchange(state.tally[work].triangles, 0)});
        }
    }
}

/// The variant the game says it shows; an empty file is one it is just writing.
void Recorder::readTurn() {
    std::ifstream file{settings_.folder / "turn"};
    std::string turn;
    if (file >> turn && turn != turn_) {
        turn_ = turn;
        events_.push_back({.what = Event::What::Turn, .turn = turn_});
    }
}

void Recorder::presented() {
    passesBegun_ = 0;
    const std::scoped_lock lock{mutex_};
    if (settings_.turns) {
        readTurn();
    }
    events_.push_back({.what = Event::What::Present, .at = std::chrono::steady_clock::now()});
    if (settings_.alternate && ++framesInTurn_ >= settings_.batch + settling) {
        framesInTurn_ = 0;
        changed_ = !changed_;
    }
    collect();
}

/// False while the graphics chip has not finished the chunk.
bool Recorder::readChunk(std::uint32_t index) {
    const Chunk& chunk = chunks_[index];
    std::array<std::array<std::uint64_t, 2>, chunkSize> stamps{};
    if (chunk.used == 0) {
        return true;
    }
    if (calls_.getQueryPoolResults(device_, times_, index * chunkSize, chunk.used, sizeof(stamps),
                                   stamps.data(), sizeof(stamps[0]),
                                   VK_QUERY_RESULT_64_BIT |
                                       VK_QUERY_RESULT_WITH_AVAILABILITY_BIT) != VK_SUCCESS) {
        return false;
    }
    frameMixed_ = frameMixed_ || (frameSeen_ && frameChanged_ != chunk.changed);
    frameChanged_ = chunk.changed;
    frameSeen_ = true;
    frame_.resize(works_.size());
    for (std::uint32_t i = 0; i < chunk.used; ++i) {
        Cost& cost = frame_[chunk.ending[i]];
        cost.milliseconds += ticks_.since(stamps[i][0]);
        ++cost.runs;
        if (chunk.counted[i]) {
            std::array<std::uint64_t, countKinds> counts{};
            if (calls_.getQueryPoolResults(device_, counts_, index * chunkSize + i, 1,
                                           sizeof(counts), counts.data(), sizeof(counts),
                                           VK_QUERY_RESULT_64_BIT) == VK_SUCCESS) {
                for (std::size_t k = 0; k < countKinds; ++k) {
                    cost.counts[k] += counts[k];
                }
            }
        }
    }
    return true;
}

void Recorder::collect() {
    while (!events_.empty()) {
        const Event& event = events_.front();
        if (event.what == Event::What::Chunk) {
            if (!readChunk(event.chunk)) {
                return;
            }
            free_.push_back(event.chunk);
        } else if (event.what == Event::What::Draws) {
            frame_.resize(works_.size());
            frame_[event.work].draws += event.draws;
            frame_[event.work].triangles += event.triangles;
        } else if (event.what == Event::What::Turn) {
            startBatch();
            batchTurn_ = event.turn;
            sinceTurn_ = 0;
        } else {
            frameEnds(event.at);
        }
        events_.pop_front();
    }
}

void Recorder::frameEnds(std::chrono::steady_clock::time_point at) {
    const double wall = std::chrono::duration<double, std::milli>(at - lastPresent_).count();
    lastPresent_ = at;
    if (frameSeen_ && (frameMixed_ || frameChanged_ != batchChanged_)) {
        // The turn went to the other variant: what the old batch lacks is not made up.
        startBatch();
        batchChanged_ = frameChanged_;
        sinceTurn_ = 0;
    } else if (++sinceTurn_ > (settings_.turns       ? gameSettling
                               : settings_.alternate ? settling / 2
                                                     : 0)) {
        batch_.resize(works_.size());
        for (std::size_t i = 0; i < frame_.size(); ++i) {
            batch_[i].milliseconds += frame_[i].milliseconds;
            batch_[i].runs += frame_[i].runs;
            batch_[i].draws += frame_[i].draws;
            batch_[i].triangles += frame_[i].triangles;
            for (std::size_t k = 0; k < countKinds; ++k) {
                batch_[i].counts[k] += frame_[i].counts[k];
            }
        }
        batchWall_ += wall;
        if (batchFrames_ % lookEvery == 0) {
            look();
        }
        const unsigned whole = settings_.alternate ? settings_.batch - settling : settings_.batch;
        if (++batchFrames_ >= whole) {
            writeBatch();
        }
    }
    frame_.assign(works_.size(), Cost{});
    frameMixed_ = false;
    frameSeen_ = false;
}

void Recorder::startBatch() {
    batch_.clear();
    batchFrames_ = 0;
    batchWall_ = 0;
    readings_ = {};
    readingCount_ = 0;
    static_cast<void>(threads_.sinceLast());
}

void Recorder::look() {
    const Reading now = sensors_.read();
    readings_.coreMhz += now.coreMhz;
    readings_.memoryMhz += now.memoryMhz;
    readings_.celsius += now.celsius;
    readings_.watts += now.watts;
    readings_.busyPercent += now.busyPercent;
    ++readingCount_;
}

void Recorder::writeBatch() {
    const double looks = std::max(readingCount_, 1U);
    const Reading now{.coreMhz = readings_.coreMhz / looks,
                      .memoryMhz = readings_.memoryMhz / looks,
                      .celsius = readings_.celsius / looks,
                      .watts = readings_.watts / looks,
                      .busyPercent = readings_.busyPercent / looks};
    const double frames = batchFrames_;
    out_ << std::format("{{\"variant\":\"{}\",\"frames\":{},\"wallMs\":{:.4f},\"coreMhz\":{:.0f},"
                        "\"memoryMhz\":{:.0f},\"celsius\":{:.1f},\"watts\":{:.1f},"
                        "\"busyPercent\":{:.0f},\"missed\":{},\"works\":[",
                        settings_.turns ? batchTurn_ : (batchChanged_ ? "B" : "A"), batchFrames_,
                        batchWall_ / frames, now.coreMhz, now.memoryMhz, now.celsius, now.watts,
                        now.busyPercent, missed_);
    bool comma = false;
    for (std::size_t i = 0; i < batch_.size(); ++i) {
        const Cost& cost = batch_[i];
        if (cost.runs == 0 && cost.draws == 0) {
            continue;
        }
        out_ << (std::exchange(comma, true) ? "," : "")
             << std::format("{{\"name\":\"{}\",\"ms\":{:.5f},\"runs\":{:.2f},\"draws\":{:.2f},"
                            "\"triangles\":{:.1f}",
                            works_[i].name(), cost.milliseconds / frames,
                            static_cast<double>(cost.runs) / frames,
                            static_cast<double>(cost.draws) / frames,
                            static_cast<double>(cost.triangles) / frames);
        if (counts_ != VK_NULL_HANDLE && works_[i].kind == Work::Kind::Pass) {
            out_ << std::format(",\"counts\":[{:.0f},{:.0f},{:.0f},{:.0f},{:.0f}]",
                                static_cast<double>(cost.counts[0]) / frames,
                                static_cast<double>(cost.counts[1]) / frames,
                                static_cast<double>(cost.counts[2]) / frames,
                                static_cast<double>(cost.counts[3]) / frames,
                                static_cast<double>(cost.counts[4]) / frames);
        }
        out_ << "}";
    }
    out_ << "],\"threads\":[";
    std::vector<Threads::Use> threads = threads_.sinceLast();
    threads.resize(std::min(threads.size(), threadsNamed));
    for (const Threads::Use& thread : threads) {
        out_ << (&thread == threads.data() ? "" : ",")
             << std::format("{{\"name\":\"{}\",\"id\":{},\"ms\":{:.4f},\"waitedMs\":{:.4f}}}",
                            thread.name, thread.id, thread.milliseconds / frames,
                            thread.waitedMilliseconds / frames);
    }
    out_ << "]}\n";
    out_.flush();
    startBatch();
}

} // namespace frame_cost
