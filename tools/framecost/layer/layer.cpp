// The Vulkan side of frame_cost: stands between a game and its driver, hands each pass, compute
// shader and draw to the Recorder, and changes the compute shaders of variant B.
#include <atomic>
#include <cstring>
#include <format>
#include <fstream>
#include <iterator>
#include <memory>
#include <shared_mutex>
#include <span>
#include <string_view>

#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>

#include "chain.hpp"
#include "chip.hpp"
#include "picture.hpp"
#include "recorder.hpp"

// Every call the layer stands in for.
#define FRAME_COST_CALLS(X)                                                                        \
    X(DestroyDevice)                                                                               \
    X(BeginCommandBuffer)                                                                          \
    X(EndCommandBuffer)                                                                            \
    X(CmdBeginRendering)                                                                           \
    X(CmdEndRendering)                                                                             \
    X(CmdBeginRenderPass)                                                                          \
    X(CmdEndRenderPass)                                                                            \
    X(CmdBeginRenderPass2)                                                                         \
    X(CmdEndRenderPass2)                                                                           \
    X(CmdDispatch)                                                                                 \
    X(CmdDispatchIndirect)                                                                         \
    X(CmdBindPipeline)                                                                             \
    X(CmdBindShadersEXT)                                                                           \
    X(CmdDraw)                                                                                     \
    X(CmdDrawIndexed)                                                                              \
    X(CmdDrawMultiEXT)                                                                             \
    X(CmdDrawMultiIndexedEXT)                                                                      \
    X(CmdDrawIndirect)                                                                             \
    X(CmdDrawIndexedIndirect)                                                                      \
    X(CmdDrawIndirectCount)                                                                        \
    X(CmdDrawIndexedIndirectCount)                                                                 \
    X(CreateShaderModule)                                                                          \
    X(CreateComputePipelines)                                                                      \
    X(CreateShadersEXT)                                                                            \
    X(CreateImageView)                                                                             \
    X(CreateRenderPass)                                                                            \
    X(CreateRenderPass2)                                                                           \
    X(CreateFramebuffer)                                                                           \
    X(QueueSubmit)                                                                                 \
    X(QueueSubmit2)                                                                                \
    X(GetDeviceQueue)                                                                              \
    X(GetDeviceQueue2)                                                                             \
    X(CreateSwapchainKHR)                                                                          \
    X(GetSwapchainImagesKHR)                                                                       \
    X(QueuePresentKHR)

// Work outside passes that `copies=1` times by its call.
#define FRAME_COST_COPIES(X)                                                                       \
    X(CopyBuffer)                                                                                  \
    X(CopyBuffer2)                                                                                 \
    X(CopyImage)                                                                                   \
    X(CopyImage2)                                                                                  \
    X(CopyBufferToImage)                                                                           \
    X(CopyBufferToImage2)                                                                          \
    X(CopyImageToBuffer)                                                                           \
    X(CopyImageToBuffer2)                                                                          \
    X(BlitImage)                                                                                   \
    X(BlitImage2)                                                                                  \
    X(ResolveImage)                                                                                \
    X(ResolveImage2)                                                                               \
    X(ClearColorImage)                                                                             \
    X(ClearDepthStencilImage)                                                                      \
    X(FillBuffer)                                                                                  \
    X(UpdateBuffer)                                                                                \
    X(PipelineBarrier)                                                                             \
    X(PipelineBarrier2)

namespace frame_cost {
namespace {

struct Next {
#define X(name) PFN_vk##name name{nullptr};
    FRAME_COST_CALLS(X)
#undef X
#define X(name) PFN_vkCmd##name name{nullptr};
    FRAME_COST_COPIES(X)
#undef X
};

/// A compute pipeline as the game made it, and what variant B binds in its place.
struct Compute {
    Recorder::WorkId work{Recorder::between};
    VkPipeline changed{VK_NULL_HANDLE};
    bool skipped{false};
};

struct Device {
    VkDevice handle{VK_NULL_HANDLE};
    PFN_vkGetDeviceProcAddr procAddr{nullptr};
    Next next;
    Settings settings;
    std::unique_ptr<Recorder> recorder;
    std::unique_ptr<Pictures> pictures;

    std::shared_mutex mutex;
    std::unordered_map<VkImageView, VkFormat> views;
    /// What a pass object says of its passes; size and layers come with the framebuffer.
    std::unordered_map<VkRenderPass, Work> passes;
    std::unordered_map<VkFramebuffer, std::uint32_t> framebufferLayers;
    std::unordered_map<VkShaderModule, std::uint64_t> modules;
    std::unordered_map<VkPipeline, Compute> computes;
    /// Compute shaders that need no pipeline (VK_EXT_shader_object); variant B only leaves them
    /// out.
    std::unordered_map<VkShaderEXT, Compute> computeShaders;
    std::unordered_map<VkCommandBuffer, Compute> bound;
};

/// All the layer knows; Vulkan's entry points are plain functions, so there is one.
struct Layer {
    PFN_vkGetInstanceProcAddr instanceProcAddr{nullptr};
    VkInstance instance{VK_NULL_HANDLE};
    std::optional<Settings> settings;
    std::shared_mutex mutex;
    /// By the loader's dispatch table, the first word of every handle a device gave out. A later
    /// device may get the table of a destroyed one.
    std::unordered_map<const void*, std::unique_ptr<Device>> devices;
    std::vector<std::unique_ptr<Device>> gone;
    std::atomic<unsigned> made{0};
};

Layer layer;

template <typename Handle> const void* tableOf(Handle handle) {
    return *reinterpret_cast<const void* const*>(handle);
}

template <typename Handle> Device& deviceOf(Handle handle) {
    thread_local const void* nearest = nullptr;
    thread_local Device* device = nullptr;
    thread_local unsigned seen = 0;
    const void* table = tableOf(handle);
    const unsigned made = layer.made.load(std::memory_order_acquire);
    if (table != nearest || seen != made) {
        const std::shared_lock lock{layer.mutex};
        device = layer.devices.at(table).get();
        nearest = table;
        seen = made;
    }
    return *device;
}

std::uint64_t hashOf(std::span<const std::byte> bytes) {
    std::uint64_t hash = 1469598103934665603U;
    for (const std::byte byte : bytes) {
        hash = (hash ^ static_cast<std::uint64_t>(byte)) * 1099511628211U;
    }
    return hash;
}

/// The hash of a shader's SPIR-V; its code is kept in `shaders/`, for its name in the report.
std::uint64_t keep(const Device& device, std::span<const std::byte> code) {
    const std::uint64_t hash = hashOf(code);
    const std::filesystem::path file =
        device.settings.folder / "shaders" / std::format("{:016x}.spv", hash);
    std::error_code ec;
    if (!std::filesystem::exists(file, ec)) {
        std::ofstream{file, std::ios::binary}.write(reinterpret_cast<const char*>(code.data()),
                                                    static_cast<std::streamsize>(code.size()));
    }
    return hash;
}

std::span<const std::byte> codeOf(const VkShaderModuleCreateInfo& info) {
    return {reinterpret_cast<const std::byte*>(info.pCode), info.codeSize};
}

// NOLINTBEGIN(bugprone-easily-swappable-parameters): Vulkan's own signatures.
VkResult VKAPI_CALL BeginCommandBuffer(VkCommandBuffer commands,
                                       const VkCommandBufferBeginInfo* info) {
    Device& device = deviceOf(commands);
    device.recorder->begin(commands);
    return device.next.BeginCommandBuffer(commands, info);
}

VkResult VKAPI_CALL EndCommandBuffer(VkCommandBuffer commands) {
    Device& device = deviceOf(commands);
    device.recorder->end(commands);
    return device.next.EndCommandBuffer(commands);
}

void VKAPI_CALL CmdBeginRendering(VkCommandBuffer commands, const VkRenderingInfo* info) {
    Device& device = deviceOf(commands);
    Work work{.kind = Work::Kind::Pass,
              .width = info->renderArea.extent.width,
              .height = info->renderArea.extent.height,
              .layers = info->layerCount,
              .depth = info->pDepthAttachment != nullptr &&
                       info->pDepthAttachment->imageView != VK_NULL_HANDLE};
    for (const VkRenderingAttachmentInfo& colour :
         std::span{info->pColorAttachments, info->colorAttachmentCount}) {
        if (colour.imageView == VK_NULL_HANDLE) {
            continue;
        }
        if (work.colours++ == 0) {
            const std::shared_lock lock{device.mutex};
            const auto view = device.views.find(colour.imageView);
            work.format = view == device.views.end() ? 0 : view->second;
        }
    }
    device.recorder->startPass(commands, work);
    device.next.CmdBeginRendering(commands, info);
}

void VKAPI_CALL CmdEndRendering(VkCommandBuffer commands) {
    Device& device = deviceOf(commands);
    device.next.CmdEndRendering(commands);
    device.recorder->endWork(commands);
}

void beginPass(Device& device, VkCommandBuffer commands, const VkRenderPassBeginInfo& info) {
    Work work{.kind = Work::Kind::Pass};
    {
        const std::shared_lock lock{device.mutex};
        if (const auto pass = device.passes.find(info.renderPass); pass != device.passes.end()) {
            work = pass->second;
        }
        if (const auto layers = device.framebufferLayers.find(info.framebuffer);
            layers != device.framebufferLayers.end()) {
            work.layers = layers->second;
        }
    }
    work.width = info.renderArea.extent.width;
    work.height = info.renderArea.extent.height;
    device.recorder->startPass(commands, work);
}

void VKAPI_CALL CmdBeginRenderPass(VkCommandBuffer commands, const VkRenderPassBeginInfo* info,
                                   VkSubpassContents contents) {
    Device& device = deviceOf(commands);
    beginPass(device, commands, *info);
    device.next.CmdBeginRenderPass(commands, info, contents);
}

void VKAPI_CALL CmdEndRenderPass(VkCommandBuffer commands) {
    Device& device = deviceOf(commands);
    device.next.CmdEndRenderPass(commands);
    device.recorder->endWork(commands);
}

void VKAPI_CALL CmdBeginRenderPass2(VkCommandBuffer commands, const VkRenderPassBeginInfo* info,
                                    const VkSubpassBeginInfo* subpass) {
    Device& device = deviceOf(commands);
    beginPass(device, commands, *info);
    device.next.CmdBeginRenderPass2(commands, info, subpass);
}

void VKAPI_CALL CmdEndRenderPass2(VkCommandBuffer commands, const VkSubpassEndInfo* info) {
    Device& device = deviceOf(commands);
    device.next.CmdEndRenderPass2(commands, info);
    device.recorder->endWork(commands);
}

void VKAPI_CALL CmdBindPipeline(VkCommandBuffer commands, VkPipelineBindPoint point,
                                VkPipeline pipeline) {
    Device& device = deviceOf(commands);
    if (point == VK_PIPELINE_BIND_POINT_COMPUTE) {
        const std::unique_lock lock{device.mutex};
        const auto known = device.computes.find(pipeline);
        const Compute compute = known == device.computes.end() ? Compute{} : known->second;
        device.bound[commands] = compute;
        if (compute.changed != VK_NULL_HANDLE && device.recorder->changed()) {
            pipeline = compute.changed;
        }
    }
    device.next.CmdBindPipeline(commands, point, pipeline);
}

void VKAPI_CALL CmdBindShadersEXT(VkCommandBuffer commands, std::uint32_t count,
                                  const VkShaderStageFlagBits* stages, const VkShaderEXT* shaders) {
    Device& device = deviceOf(commands);
    for (std::uint32_t i = 0; i < count; ++i) {
        if (stages[i] == VK_SHADER_STAGE_COMPUTE_BIT) {
            const std::unique_lock lock{device.mutex};
            const auto known = shaders == nullptr ? device.computeShaders.end()
                                                  : device.computeShaders.find(shaders[i]);
            device.bound[commands] =
                known == device.computeShaders.end() ? Compute{} : known->second;
        }
    }
    device.next.CmdBindShadersEXT(commands, count, stages, shaders);
}

/// Runs `dispatch` as the bound compute shader's work, or leaves it out where variant B does.
template <typename Dispatch>
void compute(Device& device, VkCommandBuffer commands, const Dispatch& dispatch) {
    Compute bound;
    {
        const std::shared_lock lock{device.mutex};
        const auto found = device.bound.find(commands);
        bound = found == device.bound.end() ? Compute{} : found->second;
    }
    if (bound.skipped && device.recorder->changed()) {
        return;
    }
    device.recorder->startWork(commands, bound.work);
    dispatch();
    device.recorder->endWork(commands);
}

void VKAPI_CALL CmdDispatch(VkCommandBuffer commands, std::uint32_t x, std::uint32_t y,
                            std::uint32_t z) {
    Device& device = deviceOf(commands);
    compute(device, commands, [&] {
        device.next.CmdDispatch(commands, x, y, z);
    });
}

void VKAPI_CALL CmdDispatchIndirect(VkCommandBuffer commands, VkBuffer buffer,
                                    VkDeviceSize offset) {
    Device& device = deviceOf(commands);
    compute(device, commands, [&] {
        device.next.CmdDispatchIndirect(commands, buffer, offset);
    });
}

#define X(name) constexpr char name##Name[] = #name;
FRAME_COST_COPIES(X)
#undef X

/// The layer's stand-in for the driver's call `Next::*call`, timed as work of its own.
template <auto call, const char* name, typename Signature> struct Copying;

template <auto call, const char* name, typename... Arguments>
struct Copying<call, name, void(VKAPI_PTR*)(VkCommandBuffer, Arguments...)> {
    static void VKAPI_CALL run(VkCommandBuffer commands, Arguments... arguments) {
        Device& device = deviceOf(commands);
        Recorder& recorder = *device.recorder;
        const bool timed = device.settings.copies && !recorder.inWork(commands);
        if (timed) {
            recorder.startWork(commands, recorder.idOf({.kind = Work::Kind::Call, .call = name}));
        }
        (device.next.*call)(commands, arguments...);
        if (timed) {
            recorder.endWork(commands);
        }
    }
};

void VKAPI_CALL CmdDraw(VkCommandBuffer commands, std::uint32_t vertices, std::uint32_t instances,
                        std::uint32_t firstVertex, std::uint32_t firstInstance) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, 1, std::uint64_t{vertices} * instances);
    device.next.CmdDraw(commands, vertices, instances, firstVertex, firstInstance);
}

void VKAPI_CALL CmdDrawIndexed(VkCommandBuffer commands, std::uint32_t indices,
                               std::uint32_t instances, std::uint32_t firstIndex,
                               std::int32_t vertexOffset, std::uint32_t firstInstance) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, 1, std::uint64_t{indices} * instances);
    device.next.CmdDrawIndexed(commands, indices, instances, firstIndex, vertexOffset,
                               firstInstance);
}

/// Entry `index` of an array whose entries lie `stride` bytes apart.
template <typename Entry>
const Entry& entryAt(const Entry* first, std::uint32_t index, std::uint32_t stride) {
    return *reinterpret_cast<const Entry*>(reinterpret_cast<const std::byte*>(first) +
                                           std::size_t{index} * stride);
}

void VKAPI_CALL CmdDrawMultiEXT(VkCommandBuffer commands, std::uint32_t count,
                                const VkMultiDrawInfoEXT* draws, std::uint32_t instances,
                                std::uint32_t firstInstance, std::uint32_t stride) {
    Device& device = deviceOf(commands);
    std::uint64_t vertices = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        vertices += entryAt(draws, i, stride).vertexCount;
    }
    device.recorder->draws(commands, count, vertices * instances);
    device.next.CmdDrawMultiEXT(commands, count, draws, instances, firstInstance, stride);
}

void VKAPI_CALL CmdDrawMultiIndexedEXT(VkCommandBuffer commands, std::uint32_t count,
                                       const VkMultiDrawIndexedInfoEXT* draws,
                                       std::uint32_t instances, std::uint32_t firstInstance,
                                       std::uint32_t stride, const std::int32_t* vertexOffset) {
    Device& device = deviceOf(commands);
    std::uint64_t indices = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        indices += entryAt(draws, i, stride).indexCount;
    }
    device.recorder->draws(commands, count, indices * instances);
    device.next.CmdDrawMultiIndexedEXT(commands, count, draws, instances, firstInstance, stride,
                                       vertexOffset);
}

// How many vertices an indirect draw has only the graphics chip knows.
void VKAPI_CALL CmdDrawIndirect(VkCommandBuffer commands, VkBuffer buffer, VkDeviceSize offset,
                                std::uint32_t count, std::uint32_t stride) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, count, 0);
    device.next.CmdDrawIndirect(commands, buffer, offset, count, stride);
}

void VKAPI_CALL CmdDrawIndexedIndirect(VkCommandBuffer commands, VkBuffer buffer,
                                       VkDeviceSize offset, std::uint32_t count,
                                       std::uint32_t stride) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, count, 0);
    device.next.CmdDrawIndexedIndirect(commands, buffer, offset, count, stride);
}

void VKAPI_CALL CmdDrawIndirectCount(VkCommandBuffer commands, VkBuffer buffer, VkDeviceSize offset,
                                     VkBuffer countBuffer, VkDeviceSize countOffset,
                                     std::uint32_t most, std::uint32_t stride) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, 1, 0);
    device.next.CmdDrawIndirectCount(commands, buffer, offset, countBuffer, countOffset, most,
                                     stride);
}

void VKAPI_CALL CmdDrawIndexedIndirectCount(VkCommandBuffer commands, VkBuffer buffer,
                                            VkDeviceSize offset, VkBuffer countBuffer,
                                            VkDeviceSize countOffset, std::uint32_t most,
                                            std::uint32_t stride) {
    Device& device = deviceOf(commands);
    device.recorder->draws(commands, 1, 0);
    device.next.CmdDrawIndexedIndirectCount(commands, buffer, offset, countBuffer, countOffset,
                                            most, stride);
}

VkResult VKAPI_CALL CreateShaderModule(VkDevice handle, const VkShaderModuleCreateInfo* info,
                                       const VkAllocationCallbacks* allocator,
                                       VkShaderModule* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateShaderModule(handle, info, allocator, made);
    if (result == VK_SUCCESS) {
        const std::uint64_t hash = keep(device, codeOf(*info));
        const std::unique_lock lock{device.mutex};
        device.modules[*made] = hash;
    }
    return result;
}

/// The stage's shader, from its module or from the code given in its place.
std::uint64_t shaderOf(Device& device, const VkPipelineShaderStageCreateInfo& stage) {
    if (stage.module != VK_NULL_HANDLE) {
        const std::shared_lock lock{device.mutex};
        const auto module = device.modules.find(stage.module);
        return module == device.modules.end() ? 0 : module->second;
    }
    for (auto* link = static_cast<const VkBaseInStructure*>(stage.pNext); link != nullptr;
         link = link->pNext) {
        if (link->sType == VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO) {
            return keep(device, codeOf(*reinterpret_cast<const VkShaderModuleCreateInfo*>(link)));
        }
    }
    return 0;
}

/// `original` with the SPIR-V in `file` as its shader, or null when that fails.
VkPipeline replacementOf(Device& device, VkComputePipelineCreateInfo original,
                         const std::filesystem::path& file) {
    std::ifstream in{file, std::ios::binary};
    const std::string bytes{std::istreambuf_iterator<char>{in}, {}};
    std::vector<std::uint32_t> code(bytes.size() / sizeof(std::uint32_t));
    std::memcpy(code.data(), bytes.data(), code.size() * sizeof(std::uint32_t));
    VkShaderModuleCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
    info.codeSize = code.size() * sizeof(std::uint32_t);
    info.pCode = code.data();
    VkShaderModule module = VK_NULL_HANDLE;
    VkPipeline made = VK_NULL_HANDLE;
    if (code.empty() ||
        device.next.CreateShaderModule(device.handle, &info, nullptr, &module) != VK_SUCCESS) {
        return VK_NULL_HANDLE;
    }
    original.stage.module = module;
    original.stage.pNext = nullptr;
    if (device.next.CreateComputePipelines(device.handle, VK_NULL_HANDLE, 1, &original, nullptr,
                                           &made) != VK_SUCCESS) {
        return VK_NULL_HANDLE;
    }
    return made;
}

VkResult VKAPI_CALL CreateComputePipelines(VkDevice handle, VkPipelineCache cache,
                                           std::uint32_t count,
                                           const VkComputePipelineCreateInfo* infos,
                                           const VkAllocationCallbacks* allocator,
                                           VkPipeline* made) {
    Device& device = deviceOf(handle);
    const VkResult result =
        device.next.CreateComputePipelines(handle, cache, count, infos, allocator, made);
    for (std::uint32_t i = 0; result >= VK_SUCCESS && i < count; ++i) {
        const std::uint64_t shader = shaderOf(device, infos[i].stage);
        Compute compute{.work =
                            device.recorder->idOf({.kind = Work::Kind::Compute, .shader = shader}),
                        .skipped = device.settings.skipped.contains(shader)};
        if (const auto file = device.settings.replaced.find(shader);
            file != device.settings.replaced.end()) {
            compute.changed = replacementOf(device, infos[i], file->second);
        }
        const std::unique_lock lock{device.mutex};
        device.computes[made[i]] = compute;
    }
    return result;
}

VkResult VKAPI_CALL CreateShadersEXT(VkDevice handle, std::uint32_t count,
                                     const VkShaderCreateInfoEXT* infos,
                                     const VkAllocationCallbacks* allocator, VkShaderEXT* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateShadersEXT(handle, count, infos, allocator, made);
    for (std::uint32_t i = 0; result >= VK_SUCCESS && i < count; ++i) {
        if (infos[i].stage != VK_SHADER_STAGE_COMPUTE_BIT || made[i] == VK_NULL_HANDLE) {
            continue;
        }
        const std::uint64_t shader =
            keep(device, {static_cast<const std::byte*>(infos[i].pCode), infos[i].codeSize});
        const Compute compute{
            .work = device.recorder->idOf({.kind = Work::Kind::Compute, .shader = shader}),
            .skipped = device.settings.skipped.contains(shader)};
        const std::unique_lock lock{device.mutex};
        device.computeShaders[made[i]] = compute;
    }
    return result;
}

/// The first subpass's targets name the pass.
template <typename Info> Work passOf(const Info& info) {
    Work work{.kind = Work::Kind::Pass};
    if (info.subpassCount == 0) {
        return work;
    }
    const auto& first = info.pSubpasses[0];
    for (const auto& colour : std::span{first.pColorAttachments, first.colorAttachmentCount}) {
        if (colour.attachment != VK_ATTACHMENT_UNUSED && work.colours++ == 0) {
            work.format = info.pAttachments[colour.attachment].format;
        }
    }
    work.depth = first.pDepthStencilAttachment != nullptr &&
                 first.pDepthStencilAttachment->attachment != VK_ATTACHMENT_UNUSED;
    return work;
}

VkResult VKAPI_CALL CreateRenderPass(VkDevice handle, const VkRenderPassCreateInfo* info,
                                     const VkAllocationCallbacks* allocator, VkRenderPass* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateRenderPass(handle, info, allocator, made);
    if (result == VK_SUCCESS) {
        const std::unique_lock lock{device.mutex};
        device.passes[*made] = passOf(*info);
    }
    return result;
}

VkResult VKAPI_CALL CreateRenderPass2(VkDevice handle, const VkRenderPassCreateInfo2* info,
                                      const VkAllocationCallbacks* allocator, VkRenderPass* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateRenderPass2(handle, info, allocator, made);
    if (result == VK_SUCCESS) {
        const std::unique_lock lock{device.mutex};
        device.passes[*made] = passOf(*info);
    }
    return result;
}

VkResult VKAPI_CALL CreateFramebuffer(VkDevice handle, const VkFramebufferCreateInfo* info,
                                      const VkAllocationCallbacks* allocator, VkFramebuffer* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateFramebuffer(handle, info, allocator, made);
    if (result == VK_SUCCESS) {
        const std::unique_lock lock{device.mutex};
        device.framebufferLayers[*made] = info->layers;
    }
    return result;
}

VkResult VKAPI_CALL CreateImageView(VkDevice handle, const VkImageViewCreateInfo* info,
                                    const VkAllocationCallbacks* allocator, VkImageView* made) {
    Device& device = deviceOf(handle);
    const VkResult result = device.next.CreateImageView(handle, info, allocator, made);
    if (result == VK_SUCCESS &&
        (info->subresourceRange.aspectMask & VK_IMAGE_ASPECT_COLOR_BIT) != 0) {
        const std::unique_lock lock{device.mutex};
        device.views[*made] = info->format;
    }
    return result;
}

VkResult VKAPI_CALL QueueSubmit(VkQueue queue, std::uint32_t count, const VkSubmitInfo* submits,
                                VkFence fence) {
    Device& device = deviceOf(queue);
    const VkResult result = device.next.QueueSubmit(queue, count, submits, fence);
    for (const VkSubmitInfo& submit : std::span{submits, count}) {
        for (VkCommandBuffer commands :
             std::span{submit.pCommandBuffers, submit.commandBufferCount}) {
            device.recorder->submitted(commands);
        }
    }
    return result;
}

VkResult VKAPI_CALL QueueSubmit2(VkQueue queue, std::uint32_t count, const VkSubmitInfo2* submits,
                                 VkFence fence) {
    Device& device = deviceOf(queue);
    const VkResult result = device.next.QueueSubmit2(queue, count, submits, fence);
    for (const VkSubmitInfo2& submit : std::span{submits, count}) {
        for (const VkCommandBufferSubmitInfo& commands :
             std::span{submit.pCommandBufferInfos, submit.commandBufferInfoCount}) {
            device.recorder->submitted(commands.commandBuffer);
        }
    }
    return result;
}

VkResult VKAPI_CALL QueuePresentKHR(VkQueue queue, const VkPresentInfoKHR* info) {
    Device& device = deviceOf(queue);
    device.recorder->presented();
    if (device.settings.pictures) {
        device.pictures->beforePresent(queue, *info);
    }
    return device.next.QueuePresentKHR(queue, info);
}

void VKAPI_CALL GetDeviceQueue(VkDevice handle, std::uint32_t family, std::uint32_t index,
                               VkQueue* got) {
    Device& device = deviceOf(handle);
    device.next.GetDeviceQueue(handle, family, index, got);
    device.pictures->queue(*got, family);
}

void VKAPI_CALL GetDeviceQueue2(VkDevice handle, const VkDeviceQueueInfo2* info, VkQueue* got) {
    Device& device = deviceOf(handle);
    device.next.GetDeviceQueue2(handle, info, got);
    device.pictures->queue(*got, info->queueFamilyIndex);
}

/// Notes the swapchain in the run's folder: too few images make the chip wait for the display.
void note(const Device& device, VkSwapchainKHR swapchain, const VkSwapchainCreateInfoKHR& asked) {
    std::uint32_t images = 0;
    device.next.GetSwapchainImagesKHR(device.handle, swapchain, &images, nullptr);
    std::ofstream{device.settings.folder / "swapchains", std::ofstream::app}
        << std::format("{}x{} format {} mode {} asked {} images {}\n", asked.imageExtent.width,
                       asked.imageExtent.height, static_cast<int>(asked.imageFormat),
                       static_cast<int>(asked.presentMode), asked.minImageCount, images);
}

VkResult VKAPI_CALL GetSwapchainImagesKHR(VkDevice handle, VkSwapchainKHR swapchain,
                                          std::uint32_t* count, VkImage* images) {
    return deviceOf(handle).next.GetSwapchainImagesKHR(handle, swapchain, count, images);
}

VkResult VKAPI_CALL CreateSwapchainKHR(VkDevice handle, const VkSwapchainCreateInfoKHR* info,
                                       const VkAllocationCallbacks* allocator,
                                       VkSwapchainKHR* made) {
    Device& device = deviceOf(handle);
    const VkSwapchainCreateInfoKHR asked =
        device.settings.pictures ? Pictures::readable(*info) : *info;
    const VkResult result = device.next.CreateSwapchainKHR(handle, &asked, allocator, made);
    if (result == VK_SUCCESS) {
        device.pictures->swapchain(*made, asked);
        note(device, *made, asked);
    }
    return result;
}
// NOLINTEND(bugprone-easily-swappable-parameters)

void VKAPI_CALL DestroyDevice(VkDevice handle, const VkAllocationCallbacks* allocator) {
    Device& device = deviceOf(handle);
    // The entry stays, since another thread may hold it as its nearest.
    device.next.DestroyDevice(handle, allocator);
}

VkResult VKAPI_CALL CreateInstance(const VkInstanceCreateInfo* info,
                                   const VkAllocationCallbacks* allocator, VkInstance* made) {
    auto* link = linkIn<VkLayerInstanceCreateInfo>(info->pNext,
                                                   VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO);
    if (link == nullptr) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    layer.settings = Settings::forThisProgram();
    layer.instanceProcAddr = link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;
    const auto create = reinterpret_cast<PFN_vkCreateInstance>(
        layer.instanceProcAddr(VK_NULL_HANDLE, "vkCreateInstance"));
    const VkResult result = create(info, allocator, made);
    if (result == VK_SUCCESS) {
        layer.instance = *made;
    }
    return result;
}

/// From here on the game runs without being measured, and the run's folder says why.
void refuse(const std::string& why) {
    if (layer.settings) {
        layer.settings->refuse(why);
    }
    layer.settings.reset();
}

/// Whether the game asked for host query reset itself.
bool resetsQueries(const void* chain) {
    for (auto* link = static_cast<const VkBaseInStructure*>(chain); link != nullptr;
         link = link->pNext) {
        if (link->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES) {
            return reinterpret_cast<const VkPhysicalDeviceVulkan12Features*>(link)
                       ->hostQueryReset == VK_TRUE;
        }
        if (link->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_HOST_QUERY_RESET_FEATURES) {
            return reinterpret_cast<const VkPhysicalDeviceHostQueryResetFeatures*>(link)
                       ->hostQueryReset == VK_TRUE;
        }
    }
    return false;
}

template <typename Function>
Function instanceCall(PFN_vkGetInstanceProcAddr from, const char* name) {
    return reinterpret_cast<Function>(from(layer.instance, name));
}

VkResult VKAPI_CALL CreateDevice(VkPhysicalDevice physical, const VkDeviceCreateInfo* info,
                                 const VkAllocationCallbacks* allocator, VkDevice* made) {
    auto* link =
        linkIn<VkLayerDeviceCreateInfo>(info->pNext, VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO);
    if (link == nullptr) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    const PFN_vkGetInstanceProcAddr instanceProcAddr =
        link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    const PFN_vkGetDeviceProcAddr deviceProcAddr = link->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;

    Chip chip;
    if (layer.settings) {
        chip = Chip::of(layer.instance, physical, instanceProcAddr, *info, layer.settings->counts);
        if (!chip.refusal.empty()) {
            refuse(chip.refusal);
        }
    }

    VkPhysicalDeviceHostQueryResetFeatures reset{};
    reset.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_HOST_QUERY_RESET_FEATURES;
    reset.pNext = const_cast<void*>(info->pNext);
    reset.hostQueryReset = VK_TRUE;
    VkDeviceCreateInfo asked = *info;
    std::vector<const char*> extensions(
        info->ppEnabledExtensionNames, info->ppEnabledExtensionNames + info->enabledExtensionCount);
    if (layer.settings && !resetsQueries(info->pNext)) {
        asked.pNext = &reset;
        // A game made for Vulkan before 1.2 has the call only through its extension.
        if (chip.extensions.contains(VK_EXT_HOST_QUERY_RESET_EXTENSION_NAME)) {
            extensions.push_back(VK_EXT_HOST_QUERY_RESET_EXTENSION_NAME);
        }
        asked.enabledExtensionCount = static_cast<std::uint32_t>(extensions.size());
        asked.ppEnabledExtensionNames = extensions.data();
    }
    const VkResult result = instanceCall<PFN_vkCreateDevice>(instanceProcAddr, "vkCreateDevice")(
        physical, &asked, allocator, made);
    if (result != VK_SUCCESS) {
        return result;
    }

    auto device = std::make_unique<Device>();
    device->handle = *made;
    device->procAddr = deviceProcAddr;
    const auto call = [&](const char* name) {
        return deviceProcAddr(*made, name);
    };
#define X(name)                                                                                    \
    device->next.name = reinterpret_cast<PFN_vk##name>(call("vk" #name));                          \
    if (device->next.name == nullptr) {                                                            \
        device->next.name = reinterpret_cast<PFN_vk##name>(call("vk" #name "KHR"));                \
    }
    FRAME_COST_CALLS(X)
#undef X
#define X(name)                                                                                    \
    device->next.name = reinterpret_cast<PFN_vkCmd##name>(call("vkCmd" #name));                    \
    if (device->next.name == nullptr) {                                                            \
        device->next.name = reinterpret_cast<PFN_vkCmd##name>(call("vkCmd" #name "KHR"));          \
    }
    FRAME_COST_COPIES(X)
#undef X
    PFN_vkVoidFunction resetPool = call("vkResetQueryPool");
    if (resetPool == nullptr) {
        resetPool = call("vkResetQueryPoolEXT");
    }
    if (layer.settings && resetPool == nullptr) {
        refuse("the driver has no call to reset timestamps from the processor");
    }
    if (layer.settings) {
        device->settings = *layer.settings;
        std::error_code ec;
        std::filesystem::create_directories(device->settings.folder / "shaders", ec);
        const Calls calls{
            .createQueryPool = reinterpret_cast<PFN_vkCreateQueryPool>(call("vkCreateQueryPool")),
            .resetQueryPool = reinterpret_cast<PFN_vkResetQueryPool>(resetPool),
            .getQueryPoolResults =
                reinterpret_cast<PFN_vkGetQueryPoolResults>(call("vkGetQueryPoolResults")),
            .cmdWriteTimestamp =
                reinterpret_cast<PFN_vkCmdWriteTimestamp>(call("vkCmdWriteTimestamp")),
            .cmdBeginQuery = reinterpret_cast<PFN_vkCmdBeginQuery>(call("vkCmdBeginQuery")),
            .cmdEndQuery = reinterpret_cast<PFN_vkCmdEndQuery>(call("vkCmdEndQuery"))};
        device->recorder = std::make_unique<Recorder>(device->settings, calls, *made,
                                                      Ticks{chip.nanosecondsPerTick, chip.tickBits},
                                                      Sensors{chip.address});
        if (!device->recorder->ready()) {
            refuse("the driver gave no room for the timestamps");
        }
        VkPhysicalDeviceMemoryProperties memory{};
        instanceCall<PFN_vkGetPhysicalDeviceMemoryProperties>(
            instanceProcAddr, "vkGetPhysicalDeviceMemoryProperties")(physical, &memory);
        device->pictures =
            std::make_unique<Pictures>(device->settings.folder, *made, deviceProcAddr, memory);
    }
    const std::unique_lock lock{layer.mutex};
    std::unique_ptr<Device>& place = layer.devices[tableOf(*made)];
    if (place) {
        layer.gone.push_back(std::move(place));
    }
    place = std::move(device);
    layer.made.fetch_add(1, std::memory_order_release);
    return result;
}

/// The layer's own function for `name`, for the measured program alone.
PFN_vkVoidFunction ownCall(std::string_view name) {
    if (!layer.settings) {
        return nullptr;
    }
#define X(call)                                                                                    \
    if (name == "vk" #call || name == "vk" #call "KHR") {                                          \
        return reinterpret_cast<PFN_vkVoidFunction>(call);                                         \
    }
    FRAME_COST_CALLS(X)
#undef X
    if (!layer.settings->copies) {
        return nullptr;
    }
#define X(call)                                                                                    \
    if (name == "vkCmd" #call || name == "vkCmd" #call "KHR") {                                    \
        return reinterpret_cast<PFN_vkVoidFunction>(                                               \
            Copying<&Next::call, call##Name, PFN_vkCmd##call>::run);                               \
    }
    FRAME_COST_COPIES(X)
#undef X
    return nullptr;
}

PFN_vkVoidFunction VKAPI_CALL getDeviceProcAddr(VkDevice device, const char* name) {
    const PFN_vkVoidFunction next = deviceOf(device).procAddr(device, name);
    const PFN_vkVoidFunction own = ownCall(name);
    return next != nullptr && own != nullptr ? own : next;
}

PFN_vkVoidFunction VKAPI_CALL getInstanceProcAddr(VkInstance instance, const char* name) {
    const std::string_view asked{name};
    if (asked == "vkGetInstanceProcAddr") {
        return reinterpret_cast<PFN_vkVoidFunction>(getInstanceProcAddr);
    }
    if (asked == "vkGetDeviceProcAddr") {
        return reinterpret_cast<PFN_vkVoidFunction>(getDeviceProcAddr);
    }
    if (asked == "vkCreateInstance") {
        return reinterpret_cast<PFN_vkVoidFunction>(CreateInstance);
    }
    if (asked == "vkCreateDevice") {
        return reinterpret_cast<PFN_vkVoidFunction>(CreateDevice);
    }
    if (const PFN_vkVoidFunction own = ownCall(asked)) {
        return own;
    }
    return layer.instanceProcAddr == nullptr ? nullptr : layer.instanceProcAddr(instance, name);
}

} // namespace
} // namespace frame_cost

// The one name every loader looks for: the desktop's, Android's and Wine's on Android.
extern "C" __attribute__((visibility("default"))) VkResult VKAPI_CALL
vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface* versions) {
    if (versions->loaderLayerInterfaceVersion < 2) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    versions->loaderLayerInterfaceVersion = 2;
    versions->pfnGetInstanceProcAddr = frame_cost::getInstanceProcAddr;
    versions->pfnGetDeviceProcAddr = frame_cost::getDeviceProcAddr;
    versions->pfnGetPhysicalDeviceProcAddr = nullptr;
    return VK_SUCCESS;
}
