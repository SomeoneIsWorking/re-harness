// What a graphics chip and its driver offer the timing, asked before the game gets its device.
#pragma once

#include <cstdint>
#include <string>
#include <unordered_set>

#include <vulkan/vulkan.h>

#include "sensors.hpp"

namespace frame_cost {

struct Chip {
    double nanosecondsPerTick{0};
    /// The bits a timestamp counts in, the fewest among the queues the game asked for.
    std::uint32_t tickBits{0};
    std::unordered_set<std::string> extensions;
    PciAddress address;
    /// Why the game cannot be measured on it; empty when it can.
    std::string refusal;

    /// `counts`: shader counts of each pass are wanted too.
    [[nodiscard]] static Chip of(VkInstance instance, VkPhysicalDevice physical,
                                 PFN_vkGetInstanceProcAddr procAddr,
                                 const VkDeviceCreateInfo& asked, bool counts);
};

} // namespace frame_cost
