// The timestamps of a running game's frames: who did which work, and what it cost, a batch of
// frames at a time.
//
// Every timestamp is written once all earlier work has ended, so the time between two of them
// belongs to the work recorded between them. The time before a command buffer's first one is
// waiting: for the processor, for the display, or for another program's work.
#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <deque>
#include <fstream>
#include <mutex>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

#include <vulkan/vulkan.h>

#include "sensors.hpp"
#include "settings.hpp"
#include "ticks.hpp"

namespace frame_cost {

/// The device's own entry points the recorder calls.
struct Calls {
    PFN_vkCreateQueryPool createQueryPool{nullptr};
    PFN_vkResetQueryPool resetQueryPool{nullptr};
    PFN_vkGetQueryPoolResults getQueryPoolResults{nullptr};
    PFN_vkCmdWriteTimestamp cmdWriteTimestamp{nullptr};
    PFN_vkCmdBeginQuery cmdBeginQuery{nullptr};
    PFN_vkCmdEndQuery cmdEndQuery{nullptr};
};

/// What a stretch of work was. Two of them are the same work when every field is.
struct Work {
    enum class Kind : std::uint8_t { Between, Waiting, Pass, Compute, Call, Untimed };
    Kind kind{Kind::Between};
    std::uint32_t width{0};
    std::uint32_t height{0};
    std::uint32_t layers{0};
    std::uint32_t colours{0};
    std::uint32_t format{0};
    bool depth{false};
    std::uint64_t shader{0};
    /// The Vulkan call that does it, without "vkCmd".
    std::string_view call{};
    /// Its place among its frame's, from 1, where the run tells works apart by it.
    std::uint32_t place{0};

    bool operator==(const Work&) const = default;
    /// Its name in the report, the same in every run.
    [[nodiscard]] std::string name() const;
};

class Recorder {
  public:
    using WorkId = std::uint32_t;
    static constexpr WorkId between = 0;
    static constexpr WorkId waiting = 1;
    static constexpr WorkId untimed = 2;
    /// Frames after a change of variant that may hold work of both.
    static constexpr unsigned settling = 6;

    Recorder(Settings settings, Calls calls, VkDevice device, Ticks ticks, Sensors sensors);

    /// False when the driver gave no room for the timestamps.
    [[nodiscard]] bool ready() const noexcept {
        return times_ != VK_NULL_HANDLE;
    }

    /// The number of `work`, given on its first sight.
    [[nodiscard]] WorkId idOf(const Work& work);

    /// Whether what is recorded now is variant B.
    [[nodiscard]] bool changed() const noexcept {
        return changed_.load(std::memory_order_relaxed);
    }

    void begin(VkCommandBuffer commands);
    void end(VkCommandBuffer commands);
    /// Work `work` starts and ends in `commands`, outside a render pass.
    void startWork(VkCommandBuffer commands, WorkId work);
    /// Whether `commands` is inside a pass or another work.
    [[nodiscard]] bool inWork(VkCommandBuffer commands) {
        return of(commands).work != between;
    }
    void endWork(VkCommandBuffer commands);
    /// startWork for a render pass, which gets its place in the frame if the run asks for it.
    void startPass(VkCommandBuffer commands, Work pass);
    void draws(VkCommandBuffer commands, std::uint64_t draws, std::uint64_t vertices);
    void submitted(VkCommandBuffer commands);
    void presented();

  private:
    static constexpr std::uint32_t chunkSize = 256;
    static constexpr std::uint32_t chunkCount = 1024;
    static constexpr std::size_t countKinds = 5;
    /// The same after a change the game made, which may take it some frames to carry out.
    static constexpr unsigned gameSettling = 15;
    /// Frames between two looks at the clocks, which jump about within a batch.
    static constexpr unsigned lookEvery = 5;
    /// The busiest threads a batch names.
    static constexpr std::size_t threadsNamed = 12;
    /// Passes a frame that get a place of their own; the rest share the last one.
    static constexpr std::uint32_t placesNamed = 99;

    /// A run of one command buffer's timestamps; `ending[i]` is the work timestamp i ends.
    struct Chunk {
        std::uint32_t used{0};
        std::array<WorkId, chunkSize> ending{};
        std::array<bool, chunkSize> counted{};
        bool changed{false};
    };
    /// What a command buffer draws in one work.
    struct Tally {
        std::uint64_t draws{0};
        std::uint64_t triangles{0};
    };
    struct Commands {
        std::vector<std::uint32_t> chunks;
        WorkId work{between};
        bool changed{false};
        std::uint32_t openCount{0};
        bool counting{false};
        std::vector<Tally> tally;
    };
    struct Cost {
        double milliseconds{0};
        std::uint64_t runs{0};
        std::uint64_t draws{0};
        std::uint64_t triangles{0};
        std::array<std::uint64_t, countKinds> counts{};
    };
    /// A submitted chunk, a command buffer's draws, the game's change to another variant, or a
    /// present.
    struct Event {
        enum class What : std::uint8_t { Chunk, Draws, Turn, Present };
        What what{What::Present};
        std::uint32_t chunk{0};
        WorkId work{between};
        std::uint64_t draws{0};
        std::uint64_t triangles{0};
        std::chrono::steady_clock::time_point at{};
        std::string turn{};
    };

    Commands& of(VkCommandBuffer commands);
    bool room(Commands& state);
    void stamp(VkCommandBuffer commands, Commands& state, WorkId ended, bool counted);
    void readTurn();
    void collect();
    bool readChunk(std::uint32_t index);
    void frameEnds(std::chrono::steady_clock::time_point at);
    void startBatch();
    void look();
    void writeBatch();

    Settings settings_;
    Calls calls_;
    VkDevice device_;
    Ticks ticks_;
    Sensors sensors_;
    Threads threads_;
    VkQueryPool times_{VK_NULL_HANDLE};
    VkQueryPool counts_{VK_NULL_HANDLE};

    std::mutex mutex_;
    std::vector<Work> works_;
    std::unordered_map<VkCommandBuffer, Commands> commands_;
    std::vector<Chunk> chunks_;
    std::vector<std::uint32_t> free_;
    std::deque<Event> events_;
    std::uint64_t missed_{0};

    std::atomic<bool> changed_{false};
    std::atomic<std::uint32_t> passesBegun_{0};
    unsigned framesInTurn_{0};
    std::string turn_;

    // The batch being collected.
    std::vector<Cost> frame_;
    std::vector<Cost> batch_;
    unsigned batchFrames_{0};
    bool batchChanged_{false};
    std::string batchTurn_{"A"};
    bool frameMixed_{false};
    bool frameChanged_{false};
    bool frameSeen_{false};
    unsigned sinceTurn_{0};
    std::chrono::steady_clock::time_point lastPresent_;
    double batchWall_{0};
    Reading readings_;
    unsigned readingCount_{0};
    std::ofstream out_;
};

} // namespace frame_cost
