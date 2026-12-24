#include "chip.hpp"

#include <algorithm>
#include <format>
#include <span>
#include <vector>

namespace frame_cost {
namespace {

/// The instance's functions, by the name they have since Vulkan 1.1 or their extension's.
class Instance {
  public:
    Instance(VkInstance instance, PFN_vkGetInstanceProcAddr procAddr)
        : instance_{instance}, procAddr_{procAddr} {
    }
    template <typename Function> [[nodiscard]] Function call(const std::string& name) const {
        PFN_vkVoidFunction found = procAddr_(instance_, name.c_str());
        if (found == nullptr) {
            found = procAddr_(instance_, (name + "KHR").c_str());
        }
        return reinterpret_cast<Function>(found);
    }

  private:
    VkInstance instance_;
    PFN_vkGetInstanceProcAddr procAddr_;
};

std::unordered_set<std::string> extensionsOf(const Instance& instance, VkPhysicalDevice physical) {
    const auto list = instance.call<PFN_vkEnumerateDeviceExtensionProperties>(
        "vkEnumerateDeviceExtensionProperties");
    std::uint32_t count = 0;
    list(physical, nullptr, &count, nullptr);
    std::vector<VkExtensionProperties> found(count);
    list(physical, nullptr, &count, found.data());
    std::unordered_set<std::string> names;
    for (const VkExtensionProperties& extension : found) {
        names.insert(&extension.extensionName[0]);
    }
    return names;
}

/// Whether the processor may reset timestamps, which the extension promises.
bool resetsFromProcessor(const Instance& instance, VkPhysicalDevice physical, const Chip& chip) {
    if (chip.extensions.contains(VK_EXT_HOST_QUERY_RESET_EXTENSION_NAME)) {
        return true;
    }
    const auto ask =
        instance.call<PFN_vkGetPhysicalDeviceFeatures2>("vkGetPhysicalDeviceFeatures2");
    if (ask == nullptr) {
        return false;
    }
    VkPhysicalDeviceHostQueryResetFeatures reset{};
    reset.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_HOST_QUERY_RESET_FEATURES;
    VkPhysicalDeviceFeatures2 features{};
    features.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2;
    features.pNext = &reset;
    ask(physical, &features);
    return reset.hostQueryReset == VK_TRUE;
}

PciAddress addressOf(const Instance& instance, VkPhysicalDevice physical, const Chip& chip) {
    const auto ask =
        instance.call<PFN_vkGetPhysicalDeviceProperties2>("vkGetPhysicalDeviceProperties2");
    if (ask == nullptr || !chip.extensions.contains(VK_EXT_PCI_BUS_INFO_EXTENSION_NAME)) {
        return {};
    }
    VkPhysicalDevicePCIBusInfoPropertiesEXT pci{};
    pci.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PCI_BUS_INFO_PROPERTIES_EXT;
    VkPhysicalDeviceProperties2 properties{};
    properties.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
    properties.pNext = &pci;
    ask(physical, &properties);
    return {.domain = pci.pciDomain,
            .bus = pci.pciBus,
            .device = pci.pciDevice,
            .function = pci.pciFunction};
}

} // namespace

Chip Chip::of(VkInstance instance, VkPhysicalDevice physical, PFN_vkGetInstanceProcAddr procAddr,
              const VkDeviceCreateInfo& asked, bool counts) {
    const Instance calls{instance, procAddr};
    Chip chip;
    chip.extensions = extensionsOf(calls, physical);
    chip.address = addressOf(calls, physical, chip);

    VkPhysicalDeviceProperties properties{};
    calls.call<PFN_vkGetPhysicalDeviceProperties>("vkGetPhysicalDeviceProperties")(physical,
                                                                                   &properties);
    chip.nanosecondsPerTick = properties.limits.timestampPeriod;

    std::uint32_t count = 0;
    const auto list = calls.call<PFN_vkGetPhysicalDeviceQueueFamilyProperties>(
        "vkGetPhysicalDeviceQueueFamilyProperties");
    list(physical, &count, nullptr);
    std::vector<VkQueueFamilyProperties> families(count);
    list(physical, &count, families.data());
    constexpr VkQueueFlags works =
        VkQueueFlags{VK_QUEUE_GRAPHICS_BIT} | VkQueueFlags{VK_QUEUE_COMPUTE_BIT};
    chip.tickBits = 64;
    for (const VkDeviceQueueCreateInfo& queue :
         std::span{asked.pQueueCreateInfos, asked.queueCreateInfoCount}) {
        const VkQueueFamilyProperties& family = families.at(queue.queueFamilyIndex);
        // A queue that only copies never gets a timestamp.
        if ((family.queueFlags & works) == 0) {
            continue;
        }
        if (family.timestampValidBits == 0) {
            chip.refusal = std::format("{} writes no timestamps on queue family {}",
                                       &properties.deviceName[0], queue.queueFamilyIndex);
        }
        chip.tickBits = std::min(chip.tickBits, family.timestampValidBits);
    }

    if (!(chip.nanosecondsPerTick > 0)) {
        chip.refusal = std::format("{} does not say how long a tick of its timestamps is",
                                   &properties.deviceName[0]);
    } else if (!resetsFromProcessor(calls, physical, chip)) {
        chip.refusal =
            std::format("{} cannot reset timestamps from the processor", &properties.deviceName[0]);
    }
    VkPhysicalDeviceFeatures features{};
    calls.call<PFN_vkGetPhysicalDeviceFeatures>("vkGetPhysicalDeviceFeatures")(physical, &features);
    if (counts && features.pipelineStatisticsQuery != VK_TRUE) {
        chip.refusal = std::format("{} counts no vertices or pixels; measure without counts=1",
                                   &properties.deviceName[0]);
    }
    return chip;
}

} // namespace frame_cost
