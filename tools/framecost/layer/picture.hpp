// The game's own picture, saved at a present when the file `picture` in the layer's folder names
// it: what the desktop shows of the game can be dark or covered.
#pragma once

#include <cstdint>
#include <filesystem>
#include <mutex>
#include <string>
#include <unordered_map>

#include <vulkan/vulkan.h>

namespace frame_cost {

class Pictures {
  public:
    /// `folder` holds the request and gets `NAME.ppm`. `device` outlives this.
    Pictures(std::filesystem::path folder, VkDevice device, PFN_vkGetDeviceProcAddr procAddr,
             const VkPhysicalDeviceMemoryProperties& memory);

    /// The game got this queue; a picture is copied on the queue that presents it.
    void queue(VkQueue queue, std::uint32_t family);
    /// What the game asks for, with its images made readable.
    [[nodiscard]] static VkSwapchainCreateInfoKHR readable(VkSwapchainCreateInfoKHR info);
    void swapchain(VkSwapchainKHR made, const VkSwapchainCreateInfoKHR& info);

    /// Before a present: saves the picture asked for, if any, which stalls this one frame. The
    /// present's semaphores are signalled again after it.
    void beforePresent(VkQueue queue, const VkPresentInfoKHR& info);

  private:
    struct Chain {
        VkFormat format{VK_FORMAT_UNDEFINED};
        VkExtent2D extent{};
    };
    struct Copy;

    bool save(VkQueue queue, std::uint32_t family, const VkPresentInfoKHR& info, const Chain& chain,
              const std::filesystem::path& to);

    std::filesystem::path folder_;
    VkDevice device_;
    PFN_vkGetDeviceProcAddr procAddr_;
    VkPhysicalDeviceMemoryProperties memory_;
    std::mutex mutex_;
    std::unordered_map<VkQueue, std::uint32_t> families_;
    std::unordered_map<VkSwapchainKHR, Chain> chains_;
    unsigned presents_{0};
};

} // namespace frame_cost
