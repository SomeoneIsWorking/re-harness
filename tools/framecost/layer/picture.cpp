#include "picture.hpp"

#include <array>
#include <fstream>
#include <optional>
#include <vector>

namespace frame_cost {
namespace {

/// Presents between two looks for a request.
constexpr unsigned lookEvery = 10;

/// Where red, green and blue lie in a pixel's four bytes; nothing for a format this does not read.
std::optional<std::array<std::size_t, 3>> channels(VkFormat format) {
    switch (format) {
    case VK_FORMAT_B8G8R8A8_UNORM:
    case VK_FORMAT_B8G8R8A8_SRGB:
        return std::array<std::size_t, 3>{2, 1, 0};
    case VK_FORMAT_R8G8B8A8_UNORM:
    case VK_FORMAT_R8G8B8A8_SRGB:
        return std::array<std::size_t, 3>{0, 1, 2};
    default:
        return std::nullopt;
    }
}

} // namespace

/// The Vulkan objects of one copy, freed with it.
struct Pictures::Copy {
    Copy(VkDevice on, PFN_vkGetDeviceProcAddr from) : device{on}, procAddr{from} {
    }
    Copy(const Copy&) = delete;
    Copy& operator=(const Copy&) = delete;
    Copy(Copy&&) = delete;
    Copy& operator=(Copy&&) = delete;
    ~Copy() {
        call<PFN_vkDestroyFence>("vkDestroyFence")(device, fence, nullptr);
        call<PFN_vkDestroyCommandPool>("vkDestroyCommandPool")(device, pool, nullptr);
        call<PFN_vkDestroyBuffer>("vkDestroyBuffer")(device, buffer, nullptr);
        call<PFN_vkFreeMemory>("vkFreeMemory")(device, memory, nullptr);
    }

    template <typename Function> [[nodiscard]] Function call(const char* name) const {
        return reinterpret_cast<Function>(procAddr(device, name));
    }

    VkDevice device;
    PFN_vkGetDeviceProcAddr procAddr;
    VkFence fence{VK_NULL_HANDLE};
    VkCommandPool pool{VK_NULL_HANDLE};
    VkBuffer buffer{VK_NULL_HANDLE};
    VkDeviceMemory memory{VK_NULL_HANDLE};
};

Pictures::Pictures(std::filesystem::path folder, VkDevice device, PFN_vkGetDeviceProcAddr procAddr,
                   const VkPhysicalDeviceMemoryProperties& memory)
    : folder_{std::move(folder)}, device_{device}, procAddr_{procAddr}, memory_{memory} {
}

void Pictures::queue(VkQueue queue, std::uint32_t family) {
    const std::scoped_lock lock{mutex_};
    families_[queue] = family;
}

VkSwapchainCreateInfoKHR Pictures::readable(VkSwapchainCreateInfoKHR info) {
    info.imageUsage |= static_cast<VkImageUsageFlags>(VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
    return info;
}

void Pictures::swapchain(VkSwapchainKHR made, const VkSwapchainCreateInfoKHR& info) {
    const std::scoped_lock lock{mutex_};
    chains_[made] = {.format = info.imageFormat, .extent = info.imageExtent};
}

void Pictures::beforePresent(VkQueue queue, const VkPresentInfoKHR& info) {
    const std::scoped_lock lock{mutex_};
    if (++presents_ % lookEvery != 0 || info.swapchainCount != 1) {
        return;
    }
    const std::filesystem::path request = folder_ / "picture";
    std::string name;
    if (!(std::ifstream{request} >> name)) {
        return;
    }
    std::error_code ec;
    std::filesystem::remove(request, ec);
    const auto family = families_.find(queue);
    const auto chain = chains_.find(info.pSwapchains[0]);
    if (family == families_.end() || chain == chains_.end()) {
        return;
    }
    const std::filesystem::path part = folder_ / (name + ".part");
    if (save(queue, family->second, info, chain->second, part)) {
        std::filesystem::rename(part, folder_ / (name + ".ppm"), ec);
    }
}

bool Pictures::save(VkQueue queue, std::uint32_t family, const VkPresentInfoKHR& info,
                    const Chain& chain, const std::filesystem::path& to) {
    const auto order = channels(chain.format);
    if (!order) {
        return false;
    }
    Copy copy{device_, procAddr_};

    std::uint32_t count = 0;
    const auto images = copy.call<PFN_vkGetSwapchainImagesKHR>("vkGetSwapchainImagesKHR");
    images(device_, info.pSwapchains[0], &count, nullptr);
    std::vector<VkImage> all(count);
    images(device_, info.pSwapchains[0], &count, all.data());
    const VkImage image = all.at(info.pImageIndices[0]);

    const VkDeviceSize size = VkDeviceSize{4} * chain.extent.width * chain.extent.height;
    VkBufferCreateInfo bytes{};
    bytes.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    bytes.size = size;
    bytes.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    if (copy.call<PFN_vkCreateBuffer>("vkCreateBuffer")(device_, &bytes, nullptr, &copy.buffer) !=
        VK_SUCCESS) {
        return false;
    }
    VkMemoryRequirements needs{};
    copy.call<PFN_vkGetBufferMemoryRequirements>("vkGetBufferMemoryRequirements")(
        device_, copy.buffer, &needs);
    constexpr VkMemoryPropertyFlags seen =
        VkMemoryPropertyFlags{VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT} |
        VkMemoryPropertyFlags{VK_MEMORY_PROPERTY_HOST_COHERENT_BIT};
    VkMemoryAllocateInfo room{};
    room.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
    room.allocationSize = needs.size;
    while (room.memoryTypeIndex < memory_.memoryTypeCount &&
           ((needs.memoryTypeBits >> room.memoryTypeIndex & 1U) == 0 ||
            (memory_.memoryTypes[room.memoryTypeIndex].propertyFlags & seen) != seen)) {
        ++room.memoryTypeIndex;
    }
    void* mapped = nullptr;
    if (copy.call<PFN_vkAllocateMemory>("vkAllocateMemory")(device_, &room, nullptr,
                                                            &copy.memory) != VK_SUCCESS ||
        copy.call<PFN_vkBindBufferMemory>("vkBindBufferMemory")(device_, copy.buffer, copy.memory,
                                                                0) != VK_SUCCESS ||
        copy.call<PFN_vkMapMemory>("vkMapMemory")(device_, copy.memory, 0, size, 0, &mapped) !=
            VK_SUCCESS) {
        return false;
    }

    VkCommandPoolCreateInfo pool{};
    pool.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
    pool.queueFamilyIndex = family;
    VkFenceCreateInfo fence{};
    fence.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
    if (copy.call<PFN_vkCreateCommandPool>("vkCreateCommandPool")(device_, &pool, nullptr,
                                                                  &copy.pool) != VK_SUCCESS ||
        copy.call<PFN_vkCreateFence>("vkCreateFence")(device_, &fence, nullptr, &copy.fence) !=
            VK_SUCCESS) {
        return false;
    }
    VkCommandBufferAllocateInfo one{};
    one.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
    one.commandPool = copy.pool;
    one.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    one.commandBufferCount = 1;
    VkCommandBuffer commands = VK_NULL_HANDLE;
    if (copy.call<PFN_vkAllocateCommandBuffers>("vkAllocateCommandBuffers")(
            device_, &one, &commands) != VK_SUCCESS) {
        return false;
    }
    // The loader does this for the game's own; the layers below find their device by it.
    *reinterpret_cast<void**>(commands) = *reinterpret_cast<void**>(device_);

    VkCommandBufferBeginInfo begin{};
    begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
    begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    copy.call<PFN_vkBeginCommandBuffer>("vkBeginCommandBuffer")(commands, &begin);
    VkImageMemoryBarrier turn{};
    turn.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    turn.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
    turn.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    turn.oldLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
    turn.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    turn.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    turn.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    turn.image = image;
    turn.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    const auto barrier = copy.call<PFN_vkCmdPipelineBarrier>("vkCmdPipelineBarrier");
    barrier(commands, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0,
            nullptr, 0, nullptr, 1, &turn);
    VkBufferImageCopy whole{};
    whole.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    whole.imageExtent = {chain.extent.width, chain.extent.height, 1};
    copy.call<PFN_vkCmdCopyImageToBuffer>("vkCmdCopyImageToBuffer")(
        commands, image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, copy.buffer, 1, &whole);
    std::swap(turn.oldLayout, turn.newLayout);
    std::swap(turn.srcAccessMask, turn.dstAccessMask);
    barrier(commands, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0,
            nullptr, 0, nullptr, 1, &turn);
    copy.call<PFN_vkEndCommandBuffer>("vkEndCommandBuffer")(commands);

    const std::vector<VkPipelineStageFlags> stages(info.waitSemaphoreCount,
                                                   VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);
    VkSubmitInfo submit{};
    submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
    submit.waitSemaphoreCount = info.waitSemaphoreCount;
    submit.pWaitSemaphores = info.pWaitSemaphores;
    submit.pWaitDstStageMask = stages.data();
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &commands;
    submit.signalSemaphoreCount = info.waitSemaphoreCount;
    submit.pSignalSemaphores = info.pWaitSemaphores;
    if (copy.call<PFN_vkQueueSubmit>("vkQueueSubmit")(queue, 1, &submit, copy.fence) !=
            VK_SUCCESS ||
        copy.call<PFN_vkWaitForFences>("vkWaitForFences")(device_, 1, &copy.fence, VK_TRUE,
                                                          UINT64_MAX) != VK_SUCCESS) {
        return false;
    }

    const auto* pixels = static_cast<const char*>(mapped);
    std::vector<char> colours;
    colours.reserve(size / 4 * 3);
    for (VkDeviceSize at = 0; at < size; at += 4) {
        for (const std::size_t channel : *order) {
            colours.push_back(pixels[at + channel]);
        }
    }
    std::ofstream out{to, std::ofstream::binary};
    out << "P6\n" << chain.extent.width << ' ' << chain.extent.height << "\n255\n";
    out.write(colours.data(), static_cast<std::streamsize>(colours.size()));
    return static_cast<bool>(out.flush());
}

} // namespace frame_cost
