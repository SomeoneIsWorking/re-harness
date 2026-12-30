// A program with a made-up graphics chip under the layer. Its frames hold a 640x480 pass of 2 ms, a
// 320x240 pass of 1 ms and 0.5 ms between them, and it prints what the driver was asked for. With
// `compute=1` a shader object computes for 3 ms after them.
//
//   stand_in LAYER [bits=N] [period=NS] [reset=0] [frames=N] [turn=N] [compute=1]
//   stand_in --sensors SYSTEM_FOLDER      what the layer reads of a machine's files
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <string>
#include <unordered_map>

#include <dlfcn.h>
#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>

#include "sensors.hpp"

namespace stand_in {
namespace {

struct Chip {
    std::uint32_t bits{64};
    double period{1};
    bool reset{true};
    /// Its clock starts a second before a 36-bit counter of nanoseconds starts again.
    double nanoseconds{static_cast<double>(std::uint64_t{1} << 36) - 1e9};
    double passCost{0};
    std::unordered_map<std::uint32_t, std::uint64_t> stamps;
    unsigned written{0};
    unsigned passes{0};
    VkImageUsageFlags swapchainUsage{0};
};
Chip chip;

/// What a loader's handles point to: first of all its dispatch table.
struct Handle {
    const void* table;
};
int table;
Handle instance{&table};
Handle physicalDevice{&table};
Handle device{&table};
Handle queue{&table};
Handle commands{&table};
Handle timestamps{&table};
Handle passObject{&table};
Handle framebufferObject{&table};
Handle shaderObject{&table};

template <typename Vulkan> Vulkan as(Handle& handle) {
    return reinterpret_cast<Vulkan>(&handle);
}

VkResult VKAPI_CALL createInstance(const VkInstanceCreateInfo*, const VkAllocationCallbacks*,
                                   VkInstance* made) {
    *made = as<VkInstance>(instance);
    return VK_SUCCESS;
}

VkResult VKAPI_CALL createDevice(VkPhysicalDevice, const VkDeviceCreateInfo* info,
                                 const VkAllocationCallbacks*, VkDevice* made) {
    std::printf("extensions %u\n", info->enabledExtensionCount);
    *made = as<VkDevice>(device);
    return VK_SUCCESS;
}

VkResult VKAPI_CALL extensions(VkPhysicalDevice, const char*, std::uint32_t* count,
                               VkExtensionProperties* list) {
    if (list != nullptr && chip.reset) {
        std::snprintf(&list->extensionName[0], sizeof(list->extensionName), "%s",
                      VK_EXT_HOST_QUERY_RESET_EXTENSION_NAME);
    }
    *count = chip.reset ? 1 : 0;
    return VK_SUCCESS;
}

void VKAPI_CALL properties(VkPhysicalDevice, VkPhysicalDeviceProperties* got) {
    *got = {};
    std::snprintf(&got->deviceName[0], sizeof(got->deviceName), "the made-up chip");
    got->limits.timestampPeriod = static_cast<float>(chip.period);
}

void VKAPI_CALL features(VkPhysicalDevice, VkPhysicalDeviceFeatures* got) {
    *got = {};
}

void VKAPI_CALL families(VkPhysicalDevice, std::uint32_t* count, VkQueueFamilyProperties* list) {
    if (list != nullptr) {
        *list = {.queueFlags = VK_QUEUE_GRAPHICS_BIT,
                 .queueCount = 1,
                 .timestampValidBits = chip.bits,
                 .minImageTransferGranularity = {}};
    }
    *count = 1;
}

void VKAPI_CALL memories(VkPhysicalDevice, VkPhysicalDeviceMemoryProperties* got) {
    *got = {};
}

VkResult VKAPI_CALL begin(VkCommandBuffer, const VkCommandBufferBeginInfo*) {
    return VK_SUCCESS;
}

VkResult VKAPI_CALL end(VkCommandBuffer) {
    return VK_SUCCESS;
}

VkResult VKAPI_CALL createPass(VkDevice, const VkRenderPassCreateInfo*,
                               const VkAllocationCallbacks*, VkRenderPass* made) {
    *made = as<VkRenderPass>(passObject);
    return VK_SUCCESS;
}

VkResult VKAPI_CALL createFramebuffer(VkDevice, const VkFramebufferCreateInfo*,
                                      const VkAllocationCallbacks*, VkFramebuffer* made) {
    *made = as<VkFramebuffer>(framebufferObject);
    return VK_SUCCESS;
}

void VKAPI_CALL beginPass(VkCommandBuffer, const VkRenderPassBeginInfo* info, VkSubpassContents) {
    chip.passCost = info->renderArea.extent.width == 640 ? 2e6 : 1e6;
    ++chip.passes;
}

void VKAPI_CALL endPass(VkCommandBuffer) {
    chip.nanoseconds += chip.passCost;
}

void VKAPI_CALL draw(VkCommandBuffer, std::uint32_t, std::uint32_t, std::uint32_t, std::uint32_t) {
}

VkResult VKAPI_CALL createShaders(VkDevice, std::uint32_t, const VkShaderCreateInfoEXT*,
                                  const VkAllocationCallbacks*, VkShaderEXT* made) {
    *made = as<VkShaderEXT>(shaderObject);
    return VK_SUCCESS;
}

void VKAPI_CALL bindShaders(VkCommandBuffer, std::uint32_t, const VkShaderStageFlagBits*,
                            const VkShaderEXT*) {
}

void VKAPI_CALL dispatch(VkCommandBuffer, std::uint32_t, std::uint32_t, std::uint32_t) {
    chip.nanoseconds += 3e6;
}

VkResult VKAPI_CALL submit(VkQueue, std::uint32_t, const VkSubmitInfo*, VkFence) {
    return VK_SUCCESS;
}

VkResult VKAPI_CALL present(VkQueue, const VkPresentInfoKHR*) {
    return VK_SUCCESS;
}

void VKAPI_CALL getQueue(VkDevice, std::uint32_t, std::uint32_t, VkQueue* got) {
    *got = as<VkQueue>(queue);
}

VkResult VKAPI_CALL swapchainImages(VkDevice, VkSwapchainKHR, std::uint32_t* count, VkImage*) {
    *count = 3;
    return VK_SUCCESS;
}

VkResult VKAPI_CALL createSwapchain(VkDevice, const VkSwapchainCreateInfoKHR* info,
                                    const VkAllocationCallbacks*, VkSwapchainKHR*) {
    chip.swapchainUsage = info->imageUsage;
    return VK_SUCCESS;
}

VkResult VKAPI_CALL createPool(VkDevice, const VkQueryPoolCreateInfo*, const VkAllocationCallbacks*,
                               VkQueryPool* made) {
    *made = as<VkQueryPool>(timestamps);
    return VK_SUCCESS;
}

void VKAPI_CALL resetPool(VkDevice, VkQueryPool, std::uint32_t, std::uint32_t) {
}

void VKAPI_CALL writeTimestamp(VkCommandBuffer, VkPipelineStageFlagBits, VkQueryPool,
                               std::uint32_t query) {
    const auto ticks = static_cast<std::uint64_t>(chip.nanoseconds / chip.period);
    chip.stamps[query] = chip.bits >= 64 ? ticks : ticks & ((std::uint64_t{1} << chip.bits) - 1);
    ++chip.written;
}

VkResult VKAPI_CALL results(VkDevice, VkQueryPool, std::uint32_t first, std::uint32_t count,
                            std::size_t, void* data, VkDeviceSize, VkQueryResultFlags) {
    for (std::uint32_t i = 0; i < count; ++i) {
        const std::array<std::uint64_t, 2> got{chip.stamps.at(first + i), 1};
        std::memcpy(static_cast<std::byte*>(data) + i * sizeof(got), got.data(), sizeof(got));
    }
    return VK_SUCCESS;
}

template <typename Function> PFN_vkVoidFunction plain(Function* function) {
    return reinterpret_cast<PFN_vkVoidFunction>(function);
}

PFN_vkVoidFunction VKAPI_CALL deviceCall(VkDevice, const char* name) {
    static const std::map<std::string, PFN_vkVoidFunction> calls{
        {"vkBeginCommandBuffer", plain(begin)},
        {"vkEndCommandBuffer", plain(end)},
        {"vkCmdBeginRenderPass", plain(beginPass)},
        {"vkCmdEndRenderPass", plain(endPass)},
        {"vkCreateRenderPass", plain(createPass)},
        {"vkCreateFramebuffer", plain(createFramebuffer)},
        {"vkCmdDraw", plain(draw)},
        {"vkCreateShadersEXT", plain(createShaders)},
        {"vkCmdBindShadersEXT", plain(bindShaders)},
        {"vkCmdDispatch", plain(dispatch)},
        {"vkQueueSubmit", plain(submit)},
        {"vkQueuePresentKHR", plain(present)},
        {"vkGetDeviceQueue", plain(getQueue)},
        {"vkCreateSwapchainKHR", plain(createSwapchain)},
        {"vkGetSwapchainImagesKHR", plain(swapchainImages)},
        {"vkCreateQueryPool", plain(createPool)},
        {"vkResetQueryPoolEXT", plain(resetPool)},
        {"vkCmdWriteTimestamp", plain(writeTimestamp)},
        {"vkGetQueryPoolResults", plain(results)},
    };
    const auto found = calls.find(name);
    return found == calls.end() ? nullptr : found->second;
}

PFN_vkVoidFunction VKAPI_CALL instanceCall(VkInstance, const char* name) {
    static const std::map<std::string, PFN_vkVoidFunction> calls{
        {"vkCreateInstance", plain(createInstance)},
        {"vkCreateDevice", plain(createDevice)},
        {"vkEnumerateDeviceExtensionProperties", plain(extensions)},
        {"vkGetPhysicalDeviceProperties", plain(properties)},
        {"vkGetPhysicalDeviceFeatures", plain(features)},
        {"vkGetPhysicalDeviceQueueFamilyProperties", plain(families)},
        {"vkGetPhysicalDeviceMemoryProperties", plain(memories)},
    };
    const auto found = calls.find(name);
    return found == calls.end() ? nullptr : found->second;
}

/// The game's side: Vulkan as the layer gives it.
class Game {
  public:
    explicit Game(const VkNegotiateLayerInterface& layer) {
        VkLayerInstanceLink instanceLink{};
        instanceLink.pfnNextGetInstanceProcAddr = instanceCall;
        VkLayerInstanceCreateInfo instanceChain{};
        instanceChain.sType = VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO;
        instanceChain.function = VK_LAYER_LINK_INFO;
        instanceChain.u.pLayerInfo = &instanceLink;
        VkInstanceCreateInfo instanceInfo{};
        instanceInfo.pNext = &instanceChain;
        VkInstance made = VK_NULL_HANDLE;
        const auto global = [&](const char* name) {
            return layer.pfnGetInstanceProcAddr(VK_NULL_HANDLE, name);
        };
        reinterpret_cast<PFN_vkCreateInstance>(global("vkCreateInstance"))(&instanceInfo, nullptr,
                                                                           &made);

        VkLayerDeviceLink deviceLink{};
        deviceLink.pfnNextGetInstanceProcAddr = instanceCall;
        deviceLink.pfnNextGetDeviceProcAddr = deviceCall;
        VkLayerDeviceCreateInfo deviceChain{};
        deviceChain.sType = VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO;
        deviceChain.function = VK_LAYER_LINK_INFO;
        deviceChain.u.pLayerInfo = &deviceLink;
        VkDeviceQueueCreateInfo queueInfo{};
        queueInfo.queueCount = 1;
        VkDeviceCreateInfo deviceInfo{};
        deviceInfo.pNext = &deviceChain;
        deviceInfo.queueCreateInfoCount = 1;
        deviceInfo.pQueueCreateInfos = &queueInfo;
        reinterpret_cast<PFN_vkCreateDevice>(global("vkCreateDevice"))(
            as<VkPhysicalDevice>(physicalDevice), &deviceInfo, nullptr, &device_);

        const auto call = [&](const char* name) {
            return layer.pfnGetDeviceProcAddr(device_, name);
        };
        begin_ = reinterpret_cast<PFN_vkBeginCommandBuffer>(call("vkBeginCommandBuffer"));
        end_ = reinterpret_cast<PFN_vkEndCommandBuffer>(call("vkEndCommandBuffer"));
        beginPass_ = reinterpret_cast<PFN_vkCmdBeginRenderPass>(call("vkCmdBeginRenderPass"));
        endPass_ = reinterpret_cast<PFN_vkCmdEndRenderPass>(call("vkCmdEndRenderPass"));
        draw_ = reinterpret_cast<PFN_vkCmdDraw>(call("vkCmdDraw"));
        submit_ = reinterpret_cast<PFN_vkQueueSubmit>(call("vkQueueSubmit"));
        present_ = reinterpret_cast<PFN_vkQueuePresentKHR>(call("vkQueuePresentKHR"));

        // NOLINTNEXTLINE(bugprone-invalid-enum-default-initialization): the chip shows nothing.
        VkSwapchainCreateInfoKHR swapchain{};
        swapchain.imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
        VkSwapchainKHR chain = VK_NULL_HANDLE;
        reinterpret_cast<PFN_vkCreateSwapchainKHR>(call("vkCreateSwapchainKHR"))(
            device_, &swapchain, nullptr, &chain);

        // NOLINTNEXTLINE(bugprone-invalid-enum-default-initialization): the chip keeps no samples.
        std::array<VkAttachmentDescription, 2> targets{};
        targets[0].format = VK_FORMAT_B8G8R8A8_UNORM;
        targets[1].format = VK_FORMAT_D32_SFLOAT;
        const VkAttachmentReference colour{.attachment = 0,
                                           .layout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
        const VkAttachmentReference depth{
            .attachment = 1, .layout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
        VkSubpassDescription subpass{};
        subpass.colorAttachmentCount = 1;
        subpass.pColorAttachments = &colour;
        subpass.pDepthStencilAttachment = &depth;
        VkRenderPassCreateInfo passInfo{};
        passInfo.attachmentCount = targets.size();
        passInfo.pAttachments = targets.data();
        passInfo.subpassCount = 1;
        passInfo.pSubpasses = &subpass;
        reinterpret_cast<PFN_vkCreateRenderPass>(call("vkCreateRenderPass"))(device_, &passInfo,
                                                                             nullptr, &pass_);
        VkFramebufferCreateInfo framebufferInfo{};
        framebufferInfo.layers = 1;
        reinterpret_cast<PFN_vkCreateFramebuffer>(call("vkCreateFramebuffer"))(
            device_, &framebufferInfo, nullptr, &framebuffer_);

        const std::array<std::uint32_t, 2> code{VK_MAKE_API_VERSION(0, 1, 3, 0), 0};
        VkShaderCreateInfoEXT shaderInfo{};
        shaderInfo.stage = VK_SHADER_STAGE_COMPUTE_BIT;
        shaderInfo.codeSize = sizeof(code);
        shaderInfo.pCode = code.data();
        reinterpret_cast<PFN_vkCreateShadersEXT>(call("vkCreateShadersEXT"))(
            device_, 1, &shaderInfo, nullptr, &shader_);
        bindShaders_ = reinterpret_cast<PFN_vkCmdBindShadersEXT>(call("vkCmdBindShadersEXT"));
        dispatch_ = reinterpret_cast<PFN_vkCmdDispatch>(call("vkCmdDispatch"));
    }

    void frame(bool withSmallPass, bool withCompute) const {
        auto* const list = as<VkCommandBuffer>(commands);
        begin_(list, nullptr);
        pass(list, {.width = 640, .height = 480});
        chip.nanoseconds += 5e5;
        if (withSmallPass) {
            pass(list, {.width = 320, .height = 240});
        }
        if (withCompute) {
            const VkShaderStageFlagBits stage = VK_SHADER_STAGE_COMPUTE_BIT;
            bindShaders_(list, 1, &stage, &shader_);
            dispatch_(list, 1, 1, 1);
        }
        end_(list);
        VkSubmitInfo work{};
        work.commandBufferCount = 1;
        work.pCommandBuffers = &list;
        submit_(as<VkQueue>(queue), 1, &work, VK_NULL_HANDLE);
        VkPresentInfoKHR shown{};
        present_(as<VkQueue>(queue), &shown);
        // The rest until the next frame: 16 ms, as a display makes it.
        chip.nanoseconds += 12.5e6;
    }

  private:
    void pass(VkCommandBuffer list, VkExtent2D size) const {
        VkRenderPassBeginInfo info{};
        info.renderPass = pass_;
        info.framebuffer = framebuffer_;
        info.renderArea.extent = size;
        beginPass_(list, &info, VK_SUBPASS_CONTENTS_INLINE);
        draw_(list, 300, 1, 0, 0);
        endPass_(list);
    }

    VkDevice device_{VK_NULL_HANDLE};
    VkRenderPass pass_{VK_NULL_HANDLE};
    VkFramebuffer framebuffer_{VK_NULL_HANDLE};
    PFN_vkBeginCommandBuffer begin_{nullptr};
    PFN_vkEndCommandBuffer end_{nullptr};
    PFN_vkCmdBeginRenderPass beginPass_{nullptr};
    PFN_vkCmdEndRenderPass endPass_{nullptr};
    PFN_vkCmdDraw draw_{nullptr};
    VkShaderEXT shader_{VK_NULL_HANDLE};
    PFN_vkCmdBindShadersEXT bindShaders_{nullptr};
    PFN_vkCmdDispatch dispatch_{nullptr};
    PFN_vkQueueSubmit submit_{nullptr};
    PFN_vkQueuePresentKHR present_{nullptr};
};

/// With `turn`, the game changes every so many frames and says so: A, X without the small pass, A,
/// Y which is like A.
int play(const char* library, unsigned frames, unsigned turn, bool withCompute) {
    void* loaded = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (loaded == nullptr) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 1;
    }
    const auto negotiate = reinterpret_cast<PFN_vkNegotiateLoaderLayerInterfaceVersion>(
        dlsym(loaded, "vkNegotiateLoaderLayerInterfaceVersion"));
    VkNegotiateLayerInterface layer{};
    layer.sType = LAYER_NEGOTIATE_INTERFACE_STRUCT;
    layer.loaderLayerInterfaceVersion = 2;
    if (negotiate == nullptr || negotiate(&layer) != VK_SUCCESS) {
        std::fprintf(stderr, "%s is no Vulkan layer\n", library);
        return 1;
    }
    const Game game{layer};
    for (unsigned i = 0; i < frames; ++i) {
        const char variant = turn == 0 ? 'A' : "AXAY"[i / turn % 4];
        if (turn != 0 && i % turn == 0) {
            std::ofstream{std::filesystem::path{std::getenv("FRAME_COST_DIR")} / "turn"} << variant;
        }
        game.frame(variant != 'X', withCompute);
    }
    std::printf("passes %u\ntimestamps %u\nusage %u\n", chip.passes, chip.written,
                chip.swapchainUsage);
    return 0;
}

int readSensors(const char* system) {
    const frame_cost::Reading now = frame_cost::Sensors{{}, system}.read();
    std::printf("%.0f %.0f %.1f %.1f %.0f\n", now.coreMhz, now.memoryMhz, now.celsius, now.watts,
                now.busyPercent);
    return 0;
}

} // namespace
} // namespace stand_in

int main(int count, char** arguments) {
    if (count == 3 && std::strcmp(arguments[1], "--sensors") == 0) {
        return stand_in::readSensors(arguments[2]);
    }
    if (count < 2) {
        std::fprintf(
            stderr,
            "stand_in LAYER [bits=N] [period=NS] [reset=0] [frames=N] [turn=N] [compute=1]\n");
        return 1;
    }
    std::map<std::string, double> set{{"bits", 64},    {"period", 1}, {"reset", 1},
                                      {"frames", 300}, {"turn", 0},   {"compute", 0}};
    for (int i = 2; i < count; ++i) {
        const std::string option = arguments[i];
        const std::size_t equals = option.find('=');
        set[option.substr(0, equals)] = std::strtod(option.c_str() + equals + 1, nullptr);
    }
    stand_in::chip.bits = static_cast<std::uint32_t>(set["bits"]);
    stand_in::chip.period = set["period"];
    stand_in::chip.reset = set["reset"] != 0;
    return stand_in::play(arguments[1], static_cast<unsigned>(set["frames"]),
                          static_cast<unsigned>(set["turn"]), set["compute"] != 0);
}
