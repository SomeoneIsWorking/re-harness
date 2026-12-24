#include "resources.hpp"

#include <algorithm>
#include <format>
#include <fstream>

namespace frame_cost::replay {
namespace {

constexpr VkDeviceSize windowBytes = 64 << 20;
constexpr std::uint64_t patience = 10'000'000'000;
constexpr VkBufferUsageFlags copied = VkBufferUsageFlags{VK_BUFFER_USAGE_TRANSFER_SRC_BIT} |
                                      VkBufferUsageFlags{VK_BUFFER_USAGE_TRANSFER_DST_BIT};
constexpr VkAccessFlags anyAccess =
    VkAccessFlags{VK_ACCESS_MEMORY_READ_BIT} | VkAccessFlags{VK_ACCESS_MEMORY_WRITE_BIT};

void readPart(std::ifstream& file, const std::filesystem::path& name, VkDeviceSize at,
              VkDeviceSize bytes, std::byte* to) {
    file.seekg(static_cast<std::streamoff>(at));
    if (!file.read(reinterpret_cast<char*>(to), static_cast<std::streamsize>(bytes))) {
        throw Refusal{std::format("{} is shorter than the pass says", name.string())};
    }
}

/// How many bytes of the file each part takes: up to the next one, or the end.
std::vector<VkDeviceSize> sizesOf(const ImagePlan& plan) {
    std::vector<VkDeviceSize> sizes;
    for (std::size_t i = 0; i < plan.parts.size(); ++i) {
        const VkDeviceSize end =
            i + 1 < plan.parts.size() ? plan.parts[i + 1].bufferOffset : plan.bytes;
        sizes.push_back(end - plan.parts[i].bufferOffset);
        if (sizes.back() > windowBytes) {
            throw Refusal{std::format("one part of image {} is larger than {} MB", plan.file,
                                      windowBytes >> 20)};
        }
    }
    return sizes;
}

/// The layout the steps leave one part of an image in.
VkImageLayout layoutAfter(const std::vector<Step>& ran, Id image, const ImagePlan& plan,
                          const VkImageSubresourceLayers& part) {
    VkImageLayout layout = plan.layout;
    const auto within = [](std::uint32_t at, std::uint32_t first, std::uint32_t count) {
        return at >= first && at - first < count;
    };
    for (const Step& step : ran) {
        for (const Move& move : step.moves) {
            const VkImageSubresourceRange& range = move.range;
            if (move.image == image &&
                within(part.mipLevel, range.baseMipLevel, range.levelCount) &&
                within(part.baseArrayLayer, range.baseArrayLayer, range.layerCount)) {
                layout = move.to;
            }
        }
    }
    return layout;
}

} // namespace

void changeLayout(const DeviceCalls& vk, VkCommandBuffer commands, VkImage image,
                  VkImageLayout from, VkImageLayout to, const VkImageSubresourceRange& range) {
    VkImageMemoryBarrier barrier{};
    barrier.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    barrier.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
    barrier.dstAccessMask = anyAccess;
    barrier.oldLayout = from;
    barrier.newLayout = to;
    barrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.image = image;
    barrier.subresourceRange = range;
    vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                          VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, nullptr, 0, nullptr, 1,
                          &barrier);
}

void settle(const DeviceCalls& vk, VkCommandBuffer commands) {
    VkMemoryBarrier barrier{};
    barrier.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER;
    barrier.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
    barrier.dstAccessMask = anyAccess;
    vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                          VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &barrier, 0, nullptr, 0,
                          nullptr);
}

Resources::Resources(const Device& device, const Plan& plan)
    : device_{device}, plan_{plan}, memory_{device} {
    VkCommandPoolCreateInfo pool{};
    pool.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
    pool.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    pool.queueFamilyIndex = device_.family();
    must(device_.vk.CreateCommandPool(device_.handle(), &pool, nullptr, &pool_),
         "make a command pool");
    VkCommandBufferAllocateInfo commands{};
    commands.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
    commands.commandPool = pool_;
    commands.commandBufferCount = 1;
    must(device_.vk.AllocateCommandBuffers(device_.handle(), &commands, &once_),
         "make a command buffer");
    VkFenceCreateInfo fence{};
    fence.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
    must(device_.vk.CreateFence(device_.handle(), &fence, nullptr, &done_), "make a fence");
    make();
    makeViews();
    load();
}

VkBuffer Resources::makeBuffer(VkDeviceSize bytes, VkBufferUsageFlags usage) const {
    VkBufferCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    info.size = bytes;
    info.usage = usage | copied;
    VkBuffer made = VK_NULL_HANDLE;
    must(device_.vk.CreateBuffer(device_.handle(), &info, nullptr, &made), "make a buffer");
    return made;
}

VkImage Resources::makeImage(const ImagePlan& plan) const {
    VkImageFormatListCreateInfo formats{};
    formats.sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO;
    formats.viewFormatCount = static_cast<std::uint32_t>(plan.viewFormats.size());
    formats.pViewFormats = plan.viewFormats.data();
    VkImageCreateInfo info = plan.info;
    if (!plan.viewFormats.empty()) {
        info.pNext = &formats;
    }
    VkImage made = VK_NULL_HANDLE;
    must(device_.vk.CreateImage(device_.handle(), &info, nullptr, &made), "make an image");
    return made;
}

/// Makes everything before any of it gets memory, so that a pass too large takes none.
void Resources::make() {
    const VkDevice device = device_.handle();
    std::vector<VkBuffer> placed;
    window_ = makeBuffer(windowBytes, 0);
    placed.push_back(window_);
    for (const auto& [id, plan] : plan_.buffers) {
        Buffer& made = buffers_[id];
        made.buffer = makeBuffer(plan.bytes, plan.usage);
        placed.push_back(made.buffer);
        if (plan.written) {
            made.before = makeBuffer(plan.bytes, 0);
            placed.push_back(made.before);
        }
    }
    for (const auto& [id, plan] : plan_.images) {
        Image& made = images_[id];
        made.image = makeImage(plan);
        if (plan.written && plan.bytes != 0) {
            made.before = makeBuffer(plan.bytes, 0);
            placed.push_back(made.before);
        }
    }
    std::uint64_t total = 0;
    VkMemoryRequirements wanted{};
    for (const VkBuffer buffer : placed) {
        device_.vk.GetBufferMemoryRequirements(device, buffer, &wanted);
        total += wanted.size;
    }
    for (const auto& [id, image] : images_) {
        device_.vk.GetImageMemoryRequirements(device, image.image, &wanted);
        total += wanted.size;
    }
    Memory::checkTotal(total);

    for (const VkBuffer buffer : placed) {
        VkMemoryRequirements needs{};
        device_.vk.GetBufferMemoryRequirements(device, buffer, &needs);
        const VkDeviceMemory memory = memory_.take(needs, buffer == window_);
        must(device_.vk.BindBufferMemory(device, buffer, memory, 0), "place a buffer");
        if (buffer == window_) {
            void* seen = nullptr;
            must(device_.vk.MapMemory(device, memory, 0, VK_WHOLE_SIZE, 0, &seen), "map memory");
            seen_ = static_cast<std::byte*>(seen);
        }
    }
    for (const auto& [id, image] : images_) {
        device_.vk.GetImageMemoryRequirements(device, image.image, &wanted);
        must(device_.vk.BindImageMemory(device, image.image, memory_.take(wanted, false), 0),
             "place an image");
    }
}

void Resources::makeViews() {
    const VkDevice device = device_.handle();
    for (const auto& [id, plan] : plan_.views) {
        VkImageViewUsageCreateInfo usage{};
        usage.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO;
        usage.usage = plan.usage;
        VkImageViewCreateInfo info = plan.info;
        info.image = image(plan.image);
        if (plan.usage != 0) {
            info.pNext = &usage;
        }
        must(device_.vk.CreateImageView(device, &info, nullptr, &views_[id]), "make an image view");
    }
    for (const auto& [id, plan] : plan_.texels) {
        VkBufferViewCreateInfo info{};
        info.sType = VK_STRUCTURE_TYPE_BUFFER_VIEW_CREATE_INFO;
        info.buffer = buffer(plan.buffer);
        info.format = plan.format;
        info.offset = plan.offset;
        info.range = plan.range;
        must(device_.vk.CreateBufferView(device, &info, nullptr, &texels_[id]),
             "make a buffer view");
    }
    for (const auto& [id, plan] : plan_.samplers) {
        VkSamplerReductionModeCreateInfo reduction{};
        reduction.sType = VK_STRUCTURE_TYPE_SAMPLER_REDUCTION_MODE_CREATE_INFO;
        reduction.reductionMode = plan.reduction;
        VkSamplerCustomBorderColorCreateInfoEXT border{};
        border.sType = VK_STRUCTURE_TYPE_SAMPLER_CUSTOM_BORDER_COLOR_CREATE_INFO_EXT;
        border.customBorderColor = plan.border;
        border.format = plan.borderFormat;
        VkSamplerCreateInfo info = plan.info;
        if (info.borderColor == VK_BORDER_COLOR_FLOAT_CUSTOM_EXT ||
            info.borderColor == VK_BORDER_COLOR_INT_CUSTOM_EXT) {
            info.pNext = &border;
        }
        if (plan.reduction != VK_SAMPLER_REDUCTION_MODE_WEIGHTED_AVERAGE) {
            reduction.pNext = info.pNext;
            info.pNext = &reduction;
        }
        must(device_.vk.CreateSampler(device, &info, nullptr, &samplers_[id]), "make a sampler");
    }
}

void Resources::runOnce(const std::function<void(VkCommandBuffer)>& record) {
    VkCommandBufferBeginInfo begin{};
    begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
    begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    must(device_.vk.BeginCommandBuffer(once_, &begin), "begin a command buffer");
    settle(device_.vk, once_);
    record(once_);
    settle(device_.vk, once_);
    must(device_.vk.EndCommandBuffer(once_), "end a command buffer");
    VkSubmitInfo submit{};
    submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &once_;
    must(device_.vk.QueueSubmit(device_.queue(), 1, &submit, done_), "submit work");
    must(device_.vk.WaitForFences(device_.handle(), 1, &done_, VK_TRUE, patience),
         "finish one run within 10 s");
    must(device_.vk.ResetFences(device_.handle(), 1, &done_), "reset a fence");
}

void Resources::load() {
    for (const auto& [id, plan] : plan_.buffers) {
        const Buffer& made = buffers_.at(id);
        if (plan.file != "-") {
            loadBuffer(plan.written ? made.before : made.buffer, plan_.folder / plan.file,
                       plan.bytes);
        }
    }
    for (const auto& [id, plan] : plan_.images) {
        loadImage(images_.at(id), plan);
    }
}

void Resources::loadBuffer(VkBuffer to, const std::filesystem::path& file, VkDeviceSize bytes) {
    std::ifstream in{file, std::ios::binary};
    for (VkDeviceSize at = 0; at < bytes; at += windowBytes) {
        const VkBufferCopy piece{
            .srcOffset = 0, .dstOffset = at, .size = std::min(windowBytes, bytes - at)};
        readPart(in, file, at, piece.size, seen_);
        runOnce([&](VkCommandBuffer commands) {
            device_.vk.CmdCopyBuffer(commands, window_, to, 1, &piece);
        });
    }
}

void Resources::move(VkCommandBuffer commands, const Image& image, const ImagePlan& plan,
                     VkImageLayout from, VkImageLayout to) const {
    changeLayout(device_.vk, commands, image.image, from, to,
                 {.aspectMask = plan.aspects,
                  .baseMipLevel = 0,
                  .levelCount = VK_REMAINING_MIP_LEVELS,
                  .baseArrayLayer = 0,
                  .layerCount = VK_REMAINING_ARRAY_LAYERS});
}

void Resources::loadImage(const Image& image, const ImagePlan& plan) {
    const std::filesystem::path file = plan_.folder / plan.file;
    if (plan.written) {
        if (image.before != VK_NULL_HANDLE) {
            loadBuffer(image.before, file, plan.bytes);
        }
        return;
    }
    runOnce([&](VkCommandBuffer commands) {
        move(commands, image, plan, VK_IMAGE_LAYOUT_UNDEFINED,
             VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    });
    const std::vector<VkDeviceSize> sizes = sizesOf(plan);
    std::ifstream in{file, std::ios::binary};
    for (std::size_t i = 0; i < sizes.size(); ++i) {
        VkBufferImageCopy part = plan.parts[i];
        readPart(in, file, part.bufferOffset, sizes[i], seen_);
        part.bufferOffset = 0;
        runOnce([&](VkCommandBuffer commands) {
            device_.vk.CmdCopyBufferToImage(commands, window_, image.image,
                                            VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &part);
        });
    }
    runOnce([&](VkCommandBuffer commands) {
        move(commands, image, plan, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, plan.layout);
    });
}

void Resources::restore(VkCommandBuffer commands) const {
    settle(device_.vk, commands);
    for (const auto& [id, plan] : plan_.buffers) {
        if (plan.written) {
            const VkBufferCopy whole{.srcOffset = 0, .dstOffset = 0, .size = plan.bytes};
            const Buffer& made = buffers_.at(id);
            device_.vk.CmdCopyBuffer(commands, made.before, made.buffer, 1, &whole);
        }
    }
    for (const auto& [id, plan] : plan_.images) {
        if (!plan.written) {
            continue;
        }
        const Image& made = images_.at(id);
        move(commands, made, plan, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        if (!plan.parts.empty()) {
            device_.vk.CmdCopyBufferToImage(
                commands, made.before, made.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                static_cast<std::uint32_t>(plan.parts.size()), plan.parts.data());
        }
        move(commands, made, plan, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, plan.layout);
    }
    settle(device_.vk, commands);
}

void Resources::save(const std::filesystem::path& folder, const std::vector<Step>& ran) {
    std::filesystem::create_directories(folder);
    const auto write = [&](std::ofstream& out, VkDeviceSize bytes) {
        out.write(reinterpret_cast<const char*>(seen_), static_cast<std::streamsize>(bytes));
        if (!out) {
            throw Refusal{std::format("{} cannot be written", folder.string())};
        }
    };
    for (const auto& [id, plan] : plan_.buffers) {
        if (!plan.written) {
            continue;
        }
        std::ofstream out{folder / std::filesystem::path{plan.file}.filename(), std::ios::binary};
        for (VkDeviceSize at = 0; at < plan.bytes; at += windowBytes) {
            const VkBufferCopy piece{
                .srcOffset = at, .dstOffset = 0, .size = std::min(windowBytes, plan.bytes - at)};
            runOnce([&](VkCommandBuffer commands) {
                device_.vk.CmdCopyBuffer(commands, buffer(id), window_, 1, &piece);
            });
            write(out, piece.size);
        }
    }
    for (const auto& [id, plan] : plan_.images) {
        if (!plan.written || plan.parts.empty()) {
            continue;
        }
        std::ofstream out{folder / std::filesystem::path{plan.file}.filename(), std::ios::binary};
        const std::vector<VkDeviceSize> sizes = sizesOf(plan);
        for (std::size_t i = 0; i < sizes.size(); ++i) {
            VkBufferImageCopy part = plan.parts[i];
            part.bufferOffset = 0;
            // Both aspects of a depth and stencil image change their layout together.
            const VkImageSubresourceLayers& at = part.imageSubresource;
            const VkImageSubresourceRange range{.aspectMask = plan.aspects,
                                                .baseMipLevel = at.mipLevel,
                                                .levelCount = 1,
                                                .baseArrayLayer = at.baseArrayLayer,
                                                .layerCount = 1};
            const VkImageLayout left = layoutAfter(ran, id, plan, at);
            runOnce([&](VkCommandBuffer commands) {
                changeLayout(device_.vk, commands, image(id), left,
                             VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, range);
                device_.vk.CmdCopyImageToBuffer(
                    commands, image(id), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, window_, 1, &part);
                changeLayout(device_.vk, commands, image(id), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                             left, range);
            });
            write(out, sizes[i]);
        }
    }
}

} // namespace frame_cost::replay
