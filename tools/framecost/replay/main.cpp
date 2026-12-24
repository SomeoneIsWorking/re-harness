// Runs one pass of a recorded frame again and again, without a window: `replay.py` writes the plan
// and reads the batches.
//
//   frame_cost_replay PLAN RUN SECONDS
//
// RUN gets `batches.jsonl` as the layer writes it, and in `A` and `B` what each variant wrote.
// Prints figures as `name value` lines. Exit status 2: refused, with the reason on stderr.
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <filesystem>

#include <sys/resource.h>

#include "memory.hpp"
#include "pass.hpp"
#include "plan.hpp"
#include "recorder.hpp"
#include "resources.hpp"
#include "vulkan.hpp"

namespace frame_cost::replay {
namespace {

using Clock = std::chrono::steady_clock;

/// Runs that wait on the chip at once, so that it does not idle between two and change its clock.
constexpr std::size_t underWay = 3;
constexpr double warmSeconds = 0.7;
/// The time a batch is to last at least, and the runs it has.
constexpr double batchMilliseconds = 50;
constexpr unsigned fewestRuns = 10;
constexpr unsigned mostRuns = 300;
/// Batches enough for seven comparisons of three.
constexpr unsigned fewestBatches = 21;
constexpr std::uint64_t patience = 10'000'000'000;

double millisecondsSince(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}

/// Hands the chip one run after another.
class Loop {
  public:
    explicit Loop(const Device& device) : device_{device} {
        VkCommandPoolCreateInfo pool{};
        pool.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
        pool.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        pool.queueFamilyIndex = device_.family();
        VkCommandPool made = VK_NULL_HANDLE;
        must(device_.vk.CreateCommandPool(device_.handle(), &pool, nullptr, &made),
             "make a command pool");
        VkCommandBufferAllocateInfo info{};
        info.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
        info.commandPool = made;
        info.commandBufferCount = underWay;
        must(device_.vk.AllocateCommandBuffers(device_.handle(), &info, commands_.data()),
             "make command buffers");
        VkFenceCreateInfo fence{};
        fence.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
        fence.flags = VK_FENCE_CREATE_SIGNALED_BIT;
        for (VkFence& done : done_) {
            must(device_.vk.CreateFence(device_.handle(), &fence, nullptr, &done), "make a fence");
        }
    }

    template <typename Record> VkCommandBuffer run(const Record& record) {
        at_ = (at_ + 1) % underWay;
        const VkCommandBuffer commands = commands_.at(at_);
        wait(done_.at(at_));
        must(device_.vk.ResetFences(device_.handle(), 1, &done_.at(at_)), "reset a fence");
        VkCommandBufferBeginInfo begin{};
        begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
        begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        must(device_.vk.BeginCommandBuffer(commands, &begin), "begin a command buffer");
        record(commands);
        must(device_.vk.EndCommandBuffer(commands), "end a command buffer");
        VkSubmitInfo submit{};
        submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &commands;
        must(device_.vk.QueueSubmit(device_.queue(), 1, &submit, done_.at(at_)), "submit work");
        return commands;
    }

    void finish() {
        for (const VkFence done : done_) {
            wait(done);
        }
    }

  private:
    void wait(VkFence done) const {
        must(device_.vk.WaitForFences(device_.handle(), 1, &done, VK_TRUE, patience),
             "finish one run within 10 s");
    }

    const Device& device_;
    std::array<VkCommandBuffer, underWay> commands_{};
    std::array<VkFence, underWay> done_{};
    std::size_t at_{0};
};

/// Runs both variants until the clocks have risen; how long one run takes, in milliseconds.
double warmUp(Loop& loop, const Resources& resources, const Pass& pass) {
    const Clock::time_point start = Clock::now();
    unsigned runs = 0;
    double took = 0;
    while (took < warmSeconds * 1000 || runs < underWay * 2) {
        loop.run([&](VkCommandBuffer commands) {
            resources.restore(commands);
            pass.record(commands, runs % 2, nullptr);
        });
        ++runs;
        took = millisecondsSince(start);
    }
    loop.finish();
    return millisecondsSince(start) / runs;
}

void measure(const Device& device, Loop& loop, const Resources& resources, const Pass& pass,
             const std::filesystem::path& folder, double seconds) {
    const double each = warmUp(loop, resources, pass);
    Settings settings;
    settings.folder = folder;
    settings.alternate = true;
    // The recorder leaves out the first runs of a turn, and as many batches shorter.
    settings.batch =
        std::clamp(static_cast<unsigned>(batchMilliseconds / each), fewestRuns, mostRuns) +
        Recorder::settling;
    const unsigned turn = settings.batch + Recorder::settling;
    const auto wanted = static_cast<unsigned>(seconds * 1000 / (each * turn));
    const unsigned batches = std::max(wanted, fewestBatches);

    const Calls calls{.createQueryPool = device.vk.CreateQueryPool,
                      .resetQueryPool = device.vk.ResetQueryPool,
                      .getQueryPoolResults = device.vk.GetQueryPoolResults,
                      .cmdWriteTimestamp = device.vk.CmdWriteTimestamp,
                      .cmdBeginQuery = device.vk.CmdBeginQuery,
                      .cmdEndQuery = device.vk.CmdEndQuery};
    const Chip& chip = device.chip();
    Recorder recorder{settings, calls, device.handle(),
                      Ticks{chip.nanosecondsPerTick, chip.tickBits}, Sensors{chip.address}};
    if (!recorder.ready()) {
        throw Refusal{"the driver gave no room for the timestamps"};
    }
    for (unsigned i = 0; i < turn * batches; ++i) {
        const VkCommandBuffer commands = loop.run([&](VkCommandBuffer buffer) {
            resources.restore(buffer);
            recorder.begin(buffer);
            pass.record(buffer, recorder.changed() ? 1 : 0, &recorder);
            recorder.end(buffer);
        });
        recorder.submitted(commands);
        recorder.presented();
    }
    loop.finish();
    recorder.presented();
}

void replay(const std::filesystem::path& file, const std::filesystem::path& folder,
            double seconds) {
    const Plan plan = Plan::read(file);
    const Device device{plan.device};
    checkFree(device);
    std::printf("chip %s\n", &device.properties().deviceName[0]);
    Resources resources{device, plan};
    const Pass pass{device, plan, resources};
    for (std::size_t variant = 0; variant < 2; ++variant) {
        resources.runOnce([&](VkCommandBuffer commands) {
            resources.restore(commands);
            pass.record(commands, variant, nullptr);
        });
        resources.save(folder / (variant == 0 ? "A" : "B"), plan.variants.at(variant));
    }
    Loop loop{device};
    measure(device, loop, resources, pass, folder, seconds);
    const Footprint held = footprint();
    std::printf("graphicsBytes %llu\nmainBytes %llu\n",
                static_cast<unsigned long long>(held.graphicsBytes),
                static_cast<unsigned long long>(held.mainBytes));
}

} // namespace
} // namespace frame_cost::replay

int main(int count, char** arguments) {
    using namespace frame_cost::replay;
    if (count != 4) {
        std::fputs("frame_cost_replay PLAN RUN SECONDS; frame_cost.py replay calls it\n", stderr);
        return count == 2 && std::string_view{arguments[1]} == "--help" ? 0 : 1;
    }
    const rlimit most{.rlim_cur = memoryLimit, .rlim_max = memoryLimit};
    setrlimit(RLIMIT_DATA, &most);
    try {
        replay(arguments[1], arguments[2], std::strtod(arguments[3], nullptr));
    } catch (const std::exception& refused) {
        std::fprintf(stderr, "%s\n", refused.what());
        return 2;
    }
    return 0;
}
