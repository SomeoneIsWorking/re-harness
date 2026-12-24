// The images, buffers and samplers of a pass, with what was in them just before it.
#pragma once

#include <cstddef>
#include <filesystem>
#include <functional>
#include <map>
#include <string>
#include <vector>

#include <vulkan/vulkan.h>

#include "memory.hpp"
#include "plan.hpp"
#include "vulkan.hpp"

namespace frame_cost::replay {

/// Waits for all earlier work and makes its writes seen.
void settle(const DeviceCalls& vk, VkCommandBuffer commands);
/// The same for one image, which goes to another layout.
void changeLayout(const DeviceCalls& vk, VkCommandBuffer commands, VkImage image,
                  VkImageLayout from, VkImageLayout to, const VkImageSubresourceRange& range);

class Resources {
  public:
    Resources(const Device& device, const Plan& plan);

    [[nodiscard]] VkImage image(Id id) const {
        return images_.at(id).image;
    }
    [[nodiscard]] VkBuffer buffer(Id id) const {
        return id == none ? VK_NULL_HANDLE : buffers_.at(id).buffer;
    }
    [[nodiscard]] VkImageView view(Id id) const {
        return id == none ? VK_NULL_HANDLE : views_.at(id);
    }
    [[nodiscard]] VkBufferView texels(Id id) const {
        return id == none ? VK_NULL_HANDLE : texels_.at(id);
    }
    [[nodiscard]] VkSampler sampler(Id id) const {
        return id == none ? VK_NULL_HANDLE : samplers_.at(id);
    }

    /// Puts back what the pass writes, as it was before it.
    void restore(VkCommandBuffer commands) const;
    /// Writes what the pass wrote into `folder`, laid out as the files it was loaded from. `ran` is
    /// what ran last, and has ended.
    void save(const std::filesystem::path& folder, const std::vector<Step>& ran);
    /// Records with `record`, runs it and waits for its end.
    void runOnce(const std::function<void(VkCommandBuffer)>& record);

  private:
    struct Buffer {
        VkBuffer buffer{VK_NULL_HANDLE};
        /// What it held before the pass, where the pass writes it.
        VkBuffer before{VK_NULL_HANDLE};
    };
    struct Image {
        VkImage image{VK_NULL_HANDLE};
        VkBuffer before{VK_NULL_HANDLE};
    };

    [[nodiscard]] VkBuffer makeBuffer(VkDeviceSize bytes, VkBufferUsageFlags usage) const;
    [[nodiscard]] VkImage makeImage(const ImagePlan& plan) const;
    void make();
    void makeViews();
    void load();
    void loadBuffer(VkBuffer to, const std::filesystem::path& file, VkDeviceSize bytes);
    void loadImage(const Image& image, const ImagePlan& plan);
    void move(VkCommandBuffer commands, const Image& image, const ImagePlan& plan,
              VkImageLayout from, VkImageLayout to) const;

    const Device& device_;
    const Plan& plan_;
    Memory memory_;
    VkCommandPool pool_{VK_NULL_HANDLE};
    VkCommandBuffer once_{VK_NULL_HANDLE};
    VkFence done_{VK_NULL_HANDLE};
    /// The one buffer the processor sees: everything passes through it, a piece at a time.
    VkBuffer window_{VK_NULL_HANDLE};
    std::byte* seen_{nullptr};
    std::map<Id, Image> images_;
    std::map<Id, Buffer> buffers_;
    std::map<Id, VkImageView> views_;
    std::map<Id, VkBufferView> texels_;
    std::map<Id, VkSampler> samplers_;
};

} // namespace frame_cost::replay
