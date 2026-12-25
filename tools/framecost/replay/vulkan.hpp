// One Vulkan device without a window, with the features the game's device had.
#pragma once

#include <bit>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include <vulkan/vulkan.h>

#include "chip.hpp"

namespace frame_cost::replay {

/// Why a pass is not replayed.
class Refusal : public std::runtime_error {
  public:
    using std::runtime_error::runtime_error;
};

void must(VkResult result, const char* what);

#define FRAME_COST_REPLAY_CALLS(X)                                                                 \
    X(AllocateCommandBuffers)                                                                      \
    X(AllocateDescriptorSets)                                                                      \
    X(AllocateMemory)                                                                              \
    X(BeginCommandBuffer)                                                                          \
    X(BindBufferMemory)                                                                            \
    X(BindImageMemory)                                                                             \
    X(CmdBeginQuery)                                                                               \
    X(CmdBeginRendering)                                                                           \
    X(CmdBindDescriptorSets)                                                                       \
    X(CmdBindIndexBuffer)                                                                          \
    X(CmdBindPipeline)                                                                             \
    X(CmdBindVertexBuffers)                                                                        \
    X(CmdCopyBuffer)                                                                               \
    X(CmdCopyBufferToImage)                                                                        \
    X(CmdCopyImageToBuffer)                                                                        \
    X(CmdDispatch)                                                                                 \
    X(CmdDispatchIndirect)                                                                         \
    X(CmdDraw)                                                                                     \
    X(CmdDrawIndexed)                                                                              \
    X(CmdEndQuery)                                                                                 \
    X(CmdEndRendering)                                                                             \
    X(CmdPipelineBarrier)                                                                          \
    X(CmdPushConstants)                                                                            \
    X(CmdSetBlendConstants)                                                                        \
    X(CmdSetScissor)                                                                               \
    X(CmdSetStencilReference)                                                                      \
    X(CmdSetViewport)                                                                              \
    X(CmdWriteTimestamp)                                                                           \
    X(CreateBuffer)                                                                                \
    X(CreateBufferView)                                                                            \
    X(CreateCommandPool)                                                                           \
    X(CreateComputePipelines)                                                                      \
    X(CreateDescriptorPool)                                                                        \
    X(CreateDescriptorSetLayout)                                                                   \
    X(CreateFence)                                                                                 \
    X(CreateGraphicsPipelines)                                                                     \
    X(CreateImage)                                                                                 \
    X(CreateImageView)                                                                             \
    X(CreatePipelineLayout)                                                                        \
    X(CreateQueryPool)                                                                             \
    X(CreateSampler)                                                                               \
    X(CreateShaderModule)                                                                          \
    X(DestroyDevice)                                                                               \
    X(DeviceWaitIdle)                                                                              \
    X(EndCommandBuffer)                                                                            \
    X(GetBufferMemoryRequirements)                                                                 \
    X(GetDeviceQueue)                                                                              \
    X(GetImageMemoryRequirements)                                                                  \
    X(GetQueryPoolResults)                                                                         \
    X(MapMemory)                                                                                   \
    X(QueueSubmit)                                                                                 \
    X(ResetFences)                                                                                 \
    X(ResetQueryPool)                                                                              \
    X(UpdateDescriptorSets)                                                                        \
    X(WaitForFences)

struct DeviceCalls {
#define X(name) PFN_vk##name name{nullptr};
    FRAME_COST_REPLAY_CALLS(X)
#undef X
};

/// A feature structure as Vulkan lays every one of them out: its type, then booleans.
struct FeatureSet {
    std::uint32_t type{0};
    std::vector<VkBool32> enabled;
};

struct DeviceWish {
    std::uint32_t vendor{0};
    std::uint32_t device{0};
    std::vector<std::string> extensions;
    std::vector<FeatureSet> features;
};

/// Everything made on the device goes with it: the process ends right after.
class Device {
  public:
    explicit Device(const DeviceWish& wish);
    ~Device();
    Device(const Device&) = delete;
    Device& operator=(const Device&) = delete;
    Device(Device&&) = delete;
    Device& operator=(Device&&) = delete;

    [[nodiscard]] VkDevice handle() const noexcept {
        return device_;
    }
    [[nodiscard]] VkQueue queue() const noexcept {
        return queue_;
    }
    [[nodiscard]] std::uint32_t family() const noexcept {
        return family_;
    }
    [[nodiscard]] const Chip& chip() const noexcept {
        return chip_;
    }
    [[nodiscard]] const VkPhysicalDeviceProperties& properties() const noexcept {
        return properties_;
    }
    [[nodiscard]] const VkPhysicalDeviceMemoryProperties& memory() const noexcept {
        return memory_;
    }
    /// Whether a compute shader may ask for `size` threads run as one.
    [[nodiscard]] bool offersSubgroup(std::uint32_t size) const noexcept {
        return size >= subgroups_.minSubgroupSize && size <= subgroups_.maxSubgroupSize &&
               std::has_single_bit(size) &&
               (subgroups_.requiredSubgroupSizeStages & VK_SHADER_STAGE_COMPUTE_BIT) != 0;
    }

    DeviceCalls vk;

  private:
    void choose(const DeviceWish& wish);
    void open(const DeviceWish& wish);

    void* library_{nullptr};
    PFN_vkGetInstanceProcAddr procAddr_{nullptr};
    VkInstance instance_{VK_NULL_HANDLE};
    VkPhysicalDevice physical_{VK_NULL_HANDLE};
    VkDevice device_{VK_NULL_HANDLE};
    VkQueue queue_{VK_NULL_HANDLE};
    std::uint32_t family_{0};
    VkPhysicalDeviceProperties properties_{};
    VkPhysicalDeviceMemoryProperties memory_{};
    VkPhysicalDeviceSubgroupSizeControlProperties subgroups_{};
    Chip chip_;
};

} // namespace frame_cost::replay
