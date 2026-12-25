// A layer for RenderDoc alone. RenderDoc holds every initial contents of a capture in upload
// memory, which is main memory that cannot be swapped out. The large blocks of it go to the
// graphics card here; what RenderDoc writes to a mapped block is copied over when it unmaps it.
#include <algorithm>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <string_view>
#include <unordered_map>
#include <vector>

#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>

#include "chain.hpp"

#define UPLOADS_CALLS(X)                                                                           \
    X(AllocateMemory)                                                                              \
    X(FreeMemory)                                                                                  \
    X(MapMemory)                                                                                   \
    X(UnmapMemory)                                                                                 \
    X(FlushMappedMemoryRanges)                                                                     \
    X(DestroyDevice)

#define UPLOADS_OWN_CALLS(X)                                                                       \
    X(CreateBuffer)                                                                                \
    X(DestroyBuffer)                                                                               \
    X(GetBufferMemoryRequirements)                                                                 \
    X(BindBufferMemory)                                                                            \
    X(GetDeviceQueue)                                                                              \
    X(CreateCommandPool)                                                                           \
    X(DestroyCommandPool)                                                                          \
    X(AllocateCommandBuffers)                                                                      \
    X(BeginCommandBuffer)                                                                          \
    X(CmdCopyBuffer)                                                                               \
    X(CmdPipelineBarrier)                                                                          \
    X(EndCommandBuffer)                                                                            \
    X(QueueSubmit)                                                                                 \
    X(QueueWaitIdle)

namespace frame_cost {
namespace {

/// RenderDoc's blocks of initial contents start at this size; its small uploads stay where they
/// are.
constexpr VkDeviceSize smallest = 32U << 20U;
constexpr VkDeviceSize stagingSize = 16U << 20U;

struct Next {
#define X(name) PFN_vk##name name{nullptr};
    UPLOADS_CALLS(X)
    UPLOADS_OWN_CALLS(X)
#undef X
};

/// A block that lies on the card; `written` is what RenderDoc sees while it is mapped.
struct Block {
    VkBuffer whole{VK_NULL_HANDLE};
    VkDeviceSize size{0};
    VkDeviceSize offset{0};
    std::vector<std::byte> written;
};

struct Device {
    VkDevice handle{VK_NULL_HANDLE};
    PFN_vkGetDeviceProcAddr procAddr{nullptr};
    Next next;
    VkPhysicalDeviceMemoryProperties memory{};
    std::uint32_t family{0};
    VkQueue queue{VK_NULL_HANDLE};
    VkCommandPool pool{VK_NULL_HANDLE};
    VkCommandBuffer commands{VK_NULL_HANDLE};
    VkBuffer staging{VK_NULL_HANDLE};
    VkDeviceMemory stagingMemory{VK_NULL_HANDLE};
    std::byte* stagingBytes{nullptr};
    std::unordered_map<VkDeviceMemory, Block> blocks;

    [[nodiscard]] VkMemoryPropertyFlags flagsOf(std::uint32_t type) const {
        return memory.memoryTypes[type].propertyFlags;
    }
    bool prepare();
    void release();
    VkBuffer bufferOf(VkDeviceSize size, VkBufferUsageFlags usage) const;
    [[nodiscard]] bool isContents(const VkMemoryAllocateInfo& info) const;
    [[nodiscard]] std::uint32_t cardType(std::uint32_t allowed) const;
    VkResult copy(const Block& block);
};

/// All the layer knows; Vulkan's entry points are plain functions, so there is one.
struct Layer {
    PFN_vkGetInstanceProcAddr instanceProcAddr{nullptr};
    VkInstance instance{VK_NULL_HANDLE};
    std::mutex mutex;
    /// By the loader's dispatch table, the first word of the handle.
    std::unordered_map<const void*, std::unique_ptr<Device>> devices;
};

Layer layer;

const void* tableOf(VkDevice device) {
    return *reinterpret_cast<const void* const*>(device);
}

Device& deviceOf(VkDevice handle) {
    const std::scoped_lock lock{layer.mutex};
    return *layer.devices.at(tableOf(handle));
}

VkBuffer Device::bufferOf(VkDeviceSize size, VkBufferUsageFlags usage) const {
    VkBufferCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    info.size = size;
    info.usage = usage;
    VkBuffer buffer = VK_NULL_HANDLE;
    return next.CreateBuffer(handle, &info, nullptr, &buffer) == VK_SUCCESS ? buffer
                                                                            : VK_NULL_HANDLE;
}

/// The queue and the staging buffer the copies go through, made at the first block.
bool Device::prepare() {
    if (stagingBytes != nullptr) {
        return true;
    }
    next.GetDeviceQueue(handle, family, 0, &queue);
    VkCommandPoolCreateInfo asked{};
    asked.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
    asked.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    asked.queueFamilyIndex = family;
    if (next.CreateCommandPool(handle, &asked, nullptr, &pool) != VK_SUCCESS) {
        return false;
    }
    VkCommandBufferAllocateInfo wanted{};
    wanted.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
    wanted.commandPool = pool;
    wanted.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    wanted.commandBufferCount = 1;
    if (next.AllocateCommandBuffers(handle, &wanted, &commands) != VK_SUCCESS) {
        return false;
    }
    // The loader's table, for a layer below that looks handles up by it.
    std::memcpy(static_cast<void*>(commands), static_cast<const void*>(handle), sizeof(void*));
    staging = bufferOf(stagingSize, VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
    if (staging == VK_NULL_HANDLE) {
        return false;
    }
    VkMemoryRequirements needs{};
    next.GetBufferMemoryRequirements(handle, staging, &needs);
    constexpr VkMemoryPropertyFlags mapped =
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    for (std::uint32_t type = 0; type < memory.memoryTypeCount; ++type) {
        if ((needs.memoryTypeBits & (1U << type)) == 0 || (flagsOf(type) & mapped) != mapped) {
            continue;
        }
        VkMemoryAllocateInfo info{};
        info.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        info.allocationSize = needs.size;
        info.memoryTypeIndex = type;
        void* bytes = nullptr;
        if (next.AllocateMemory(handle, &info, nullptr, &stagingMemory) == VK_SUCCESS &&
            next.BindBufferMemory(handle, staging, stagingMemory, 0) == VK_SUCCESS &&
            next.MapMemory(handle, stagingMemory, 0, VK_WHOLE_SIZE, 0, &bytes) == VK_SUCCESS) {
            stagingBytes = static_cast<std::byte*>(bytes);
        }
        break;
    }
    return stagingBytes != nullptr;
}

void Device::release() {
    for (const auto& [memoryBlock, block] : blocks) {
        next.DestroyBuffer(handle, block.whole, nullptr);
    }
    next.DestroyBuffer(handle, staging, nullptr);
    next.FreeMemory(handle, stagingMemory, nullptr);
    next.DestroyCommandPool(handle, pool, nullptr);
}

/// Whether RenderDoc allocates this for initial contents. The capture's own memory has to stay as
/// it was recorded: it is either recorded with its address or mapped to be read.
bool Device::isContents(const VkMemoryAllocateInfo& info) const {
    for (auto* link = static_cast<const VkBaseInStructure*>(info.pNext); link != nullptr;
         link = link->pNext) {
        if (link->sType != VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO) {
            return false;
        }
    }
    constexpr VkMemoryPropertyFlags others =
        VK_MEMORY_PROPERTY_HOST_CACHED_BIT | VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT;
    const VkMemoryPropertyFlags flags = flagsOf(info.memoryTypeIndex);
    return info.allocationSize >= smallest && (flags & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT) != 0 &&
           (flags & others) == 0;
}

/// The card's own memory type among the `allowed` ones, or the count of types.
std::uint32_t Device::cardType(std::uint32_t allowed) const {
    for (std::uint32_t type = 0; type < memory.memoryTypeCount; ++type) {
        if ((allowed & (1U << type)) != 0 && flagsOf(type) == VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT) {
            return type;
        }
    }
    return memory.memoryTypeCount;
}

VkResult Device::copy(const Block& block) {
    for (std::size_t done = 0; done < block.written.size();) {
        const std::size_t size = std::min<std::size_t>(block.written.size() - done, stagingSize);
        std::memcpy(stagingBytes, block.written.data() + done, size);
        VkCommandBufferBeginInfo begin{};
        begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
        begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        VkResult result = next.BeginCommandBuffer(commands, &begin);
        if (result != VK_SUCCESS) {
            return result;
        }
        const VkBufferCopy region{.srcOffset = 0, .dstOffset = block.offset + done, .size = size};
        next.CmdCopyBuffer(commands, staging, block.whole, 1, &region);
        VkMemoryBarrier written{};
        written.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER;
        written.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        written.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
        next.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_TRANSFER_BIT,
                                VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &written, 0, nullptr, 0,
                                nullptr);
        next.EndCommandBuffer(commands);
        VkSubmitInfo submit{};
        submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &commands;
        result = next.QueueSubmit(queue, 1, &submit, VK_NULL_HANDLE);
        if (result == VK_SUCCESS) {
            result = next.QueueWaitIdle(queue);
        }
        if (result != VK_SUCCESS) {
            return result;
        }
        done += size;
    }
    return VK_SUCCESS;
}

// NOLINTBEGIN(bugprone-easily-swappable-parameters): Vulkan's own signatures.
VkResult VKAPI_CALL AllocateMemory(VkDevice handle, const VkMemoryAllocateInfo* info,
                                   const VkAllocationCallbacks* allocator, VkDeviceMemory* made) {
    Device& device = deviceOf(handle);
    if (!device.isContents(*info) || !device.prepare()) {
        return device.next.AllocateMemory(handle, info, allocator, made);
    }
    const VkBuffer whole = device.bufferOf(info->allocationSize, VK_BUFFER_USAGE_TRANSFER_DST_BIT);
    VkMemoryRequirements needs{};
    if (whole != VK_NULL_HANDLE) {
        device.next.GetBufferMemoryRequirements(handle, whole, &needs);
    }
    VkMemoryAllocateInfo moved = *info;
    moved.memoryTypeIndex = device.cardType(needs.memoryTypeBits);
    if (moved.memoryTypeIndex < device.memory.memoryTypeCount &&
        device.next.AllocateMemory(handle, &moved, allocator, made) == VK_SUCCESS) {
        if (device.next.BindBufferMemory(handle, whole, *made, 0) == VK_SUCCESS) {
            device.blocks[*made] = {.whole = whole, .size = info->allocationSize, .written = {}};
            return VK_SUCCESS;
        }
        device.next.FreeMemory(handle, *made, allocator);
    }
    device.next.DestroyBuffer(handle, whole, nullptr);
    std::fputs("uploads_on_card: the card had no room for a block\n", stderr);
    return device.next.AllocateMemory(handle, info, allocator, made);
}

void VKAPI_CALL FreeMemory(VkDevice handle, VkDeviceMemory memory,
                           const VkAllocationCallbacks* allocator) {
    Device& device = deviceOf(handle);
    if (const auto block = device.blocks.find(memory); block != device.blocks.end()) {
        device.next.DestroyBuffer(handle, block->second.whole, nullptr);
        device.blocks.erase(block);
    }
    device.next.FreeMemory(handle, memory, allocator);
}

VkResult VKAPI_CALL MapMemory(VkDevice handle, VkDeviceMemory memory, VkDeviceSize offset,
                              VkDeviceSize size, VkMemoryMapFlags flags, void** bytes) {
    Device& device = deviceOf(handle);
    const auto found = device.blocks.find(memory);
    if (found == device.blocks.end()) {
        return device.next.MapMemory(handle, memory, offset, size, flags, bytes);
    }
    Block& block = found->second;
    block.offset = offset;
    block.written.resize(size == VK_WHOLE_SIZE ? block.size - offset : size);
    *bytes = block.written.data();
    return VK_SUCCESS;
}

void VKAPI_CALL UnmapMemory(VkDevice handle, VkDeviceMemory memory) {
    Device& device = deviceOf(handle);
    const auto found = device.blocks.find(memory);
    if (found == device.blocks.end()) {
        device.next.UnmapMemory(handle, memory);
        return;
    }
    Block& block = found->second;
    if (const VkResult result = device.copy(block); result != VK_SUCCESS) {
        std::fprintf(stderr, "uploads_on_card: copying a block failed (%d)\n", result);
        // A replay from half a frame's contents would give a wrong pass.
        std::abort();
    }
    block.written = {};
}

/// A moved block is copied as a whole when it is unmapped.
VkResult VKAPI_CALL FlushMappedMemoryRanges(VkDevice handle, std::uint32_t count,
                                            const VkMappedMemoryRange* ranges) {
    Device& device = deviceOf(handle);
    std::vector<VkMappedMemoryRange> others;
    std::copy_if(ranges, ranges + count, std::back_inserter(others), [&](const auto& range) {
        return !device.blocks.contains(range.memory);
    });
    return others.empty() ? VK_SUCCESS
                          : device.next.FlushMappedMemoryRanges(
                                handle, static_cast<std::uint32_t>(others.size()), others.data());
}
// NOLINTEND(bugprone-easily-swappable-parameters)

void VKAPI_CALL DestroyDevice(VkDevice handle, const VkAllocationCallbacks* allocator) {
    if (handle == VK_NULL_HANDLE) {
        return;
    }
    Device& device = deviceOf(handle);
    device.release();
    device.next.DestroyDevice(handle, allocator);
}

VkResult VKAPI_CALL CreateInstance(const VkInstanceCreateInfo* info,
                                   const VkAllocationCallbacks* allocator, VkInstance* made) {
    auto* link = linkIn<VkLayerInstanceCreateInfo>(info->pNext,
                                                   VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO);
    if (link == nullptr) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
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

VkResult VKAPI_CALL CreateDevice(VkPhysicalDevice physical, const VkDeviceCreateInfo* info,
                                 const VkAllocationCallbacks* allocator, VkDevice* made) {
    auto* link =
        linkIn<VkLayerDeviceCreateInfo>(info->pNext, VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO);
    if (link == nullptr || info->queueCreateInfoCount == 0) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    const auto create = reinterpret_cast<PFN_vkCreateDevice>(
        link->u.pLayerInfo->pfnNextGetInstanceProcAddr(layer.instance, "vkCreateDevice"));
    auto device = std::make_unique<Device>();
    device->procAddr = link->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;
    if (const VkResult result = create(physical, info, allocator, made); result != VK_SUCCESS) {
        return result;
    }
    device->handle = *made;
    device->family = info->pQueueCreateInfos[0].queueFamilyIndex;
    reinterpret_cast<PFN_vkGetPhysicalDeviceMemoryProperties>(layer.instanceProcAddr(
        layer.instance, "vkGetPhysicalDeviceMemoryProperties"))(physical, &device->memory);
#define X(name)                                                                                    \
    device->next.name = reinterpret_cast<PFN_vk##name>(device->procAddr(*made, "vk" #name));
    UPLOADS_CALLS(X)
    UPLOADS_OWN_CALLS(X)
#undef X
    const std::scoped_lock lock{layer.mutex};
    layer.devices[tableOf(*made)] = std::move(device);
    return VK_SUCCESS;
}

PFN_vkVoidFunction ownCall(std::string_view name) {
#define X(call)                                                                                    \
    if (name == "vk" #call) {                                                                      \
        return reinterpret_cast<PFN_vkVoidFunction>(call);                                         \
    }
    UPLOADS_CALLS(X)
#undef X
    return nullptr;
}

PFN_vkVoidFunction VKAPI_CALL getDeviceProcAddr(VkDevice device, const char* name) {
    if (const PFN_vkVoidFunction own = ownCall(name)) {
        return own;
    }
    return deviceOf(device).procAddr(device, name);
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
