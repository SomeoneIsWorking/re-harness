// The memory a replay may take, and what it took.
#pragma once

#include <cstdint>
#include <vector>

#include <vulkan/vulkan.h>

#include "vulkan.hpp"

namespace frame_cost::replay {

/// A replay takes less than this of graphics memory, and of main memory.
inline constexpr std::uint64_t memoryLimit = 2'000'000'000;

/// Refuses to start unless `memoryLimit` of graphics memory is free, with the numbers.
void checkFree(const Device& device);

struct Footprint {
    std::uint64_t graphicsBytes{0};
    std::uint64_t mainBytes{0};
};
/// What the kernel says this process holds: graphics memory now, main memory at its highest.
[[nodiscard]] Footprint footprint();

class Memory {
  public:
    explicit Memory(const Device& device) : device_{device} {
    }

    /// Room for something the chip alone uses, or that the processor reads and writes too.
    /// Refuses what would go over the limit, before it is taken.
    [[nodiscard]] VkDeviceMemory take(const VkMemoryRequirements& wanted, bool shared);
    /// Refuses a pass whose things need more than the limit, before any of them gets its room.
    static void checkTotal(std::uint64_t bytes);

  private:
    [[nodiscard]] std::uint32_t typeOf(std::uint32_t allowed, bool shared) const;

    const Device& device_;
    std::uint64_t taken_{0};
};

} // namespace frame_cost::replay
