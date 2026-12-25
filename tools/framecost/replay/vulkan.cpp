#include "vulkan.hpp"

#include <algorithm>
#include <cstring>
#include <format>
#include <memory>
#include <unordered_set>

#include <dlfcn.h>

namespace frame_cost::replay {
namespace {

/// The head every Vulkan structure starts with, followed by a feature structure's booleans.
struct Head {
    std::uint32_t type;
    void* next;
};

} // namespace

void must(VkResult result, const char* what) {
    if (result != VK_SUCCESS) {
        throw Refusal{
            std::format("the driver could not {} (error {})", what, static_cast<int>(result))};
    }
}

Device::Device(const DeviceWish& wish) {
    library_ = dlopen("libvulkan.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library_ == nullptr) {
        throw Refusal{"there is no Vulkan loader (libvulkan.so.1)"};
    }
    procAddr_ =
        reinterpret_cast<PFN_vkGetInstanceProcAddr>(dlsym(library_, "vkGetInstanceProcAddr"));
    const auto create =
        reinterpret_cast<PFN_vkCreateInstance>(procAddr_(nullptr, "vkCreateInstance"));
    VkApplicationInfo application{};
    application.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
    application.pApplicationName = "frame_cost replay";
    application.apiVersion = VK_API_VERSION_1_4;
    VkInstanceCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    info.pApplicationInfo = &application;
    must(create(&info, nullptr, &instance_), "make an instance");
    choose(wish);
    open(wish);
}

Device::~Device() {
    if (device_ != VK_NULL_HANDLE) {
        vk.DeviceWaitIdle(device_);
        vk.DestroyDevice(device_, nullptr);
    }
}

/// The chip the pass was recorded on, or else a graphics card before any other.
void Device::choose(const DeviceWish& wish) {
    const auto call = [&](const char* name) {
        return procAddr_(instance_, name);
    };
    const auto list =
        reinterpret_cast<PFN_vkEnumeratePhysicalDevices>(call("vkEnumeratePhysicalDevices"));
    const auto describe =
        reinterpret_cast<PFN_vkGetPhysicalDeviceProperties>(call("vkGetPhysicalDeviceProperties"));
    std::uint32_t count = 0;
    list(instance_, &count, nullptr);
    std::vector<VkPhysicalDevice> found(count);
    list(instance_, &count, found.data());
    int best = -1;
    for (const VkPhysicalDevice physical : found) {
        VkPhysicalDeviceProperties properties{};
        describe(physical, &properties);
        const bool same = properties.vendorID == wish.vendor && properties.deviceID == wish.device;
        const int rank = same                                                            ? 2
                         : properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU ? 1
                                                                                         : 0;
        if (rank > best) {
            best = rank;
            physical_ = physical;
            properties_ = properties;
        }
    }
    if (physical_ == VK_NULL_HANDLE) {
        throw Refusal{"there is no graphics chip with a Vulkan driver"};
    }
    reinterpret_cast<PFN_vkGetPhysicalDeviceMemoryProperties>(
        call("vkGetPhysicalDeviceMemoryProperties"))(physical_, &memory_);
    subgroups_.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES;
    VkPhysicalDeviceProperties2 more{};
    more.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
    more.pNext = &subgroups_;
    reinterpret_cast<PFN_vkGetPhysicalDeviceProperties2>(call("vkGetPhysicalDeviceProperties2"))(
        physical_, &more);

    const auto families = reinterpret_cast<PFN_vkGetPhysicalDeviceQueueFamilyProperties>(
        call("vkGetPhysicalDeviceQueueFamilyProperties"));
    families(physical_, &count, nullptr);
    std::vector<VkQueueFamilyProperties> queues(count);
    families(physical_, &count, queues.data());
    constexpr VkQueueFlags both =
        VkQueueFlags{VK_QUEUE_GRAPHICS_BIT} | VkQueueFlags{VK_QUEUE_COMPUTE_BIT};
    const auto fits = std::ranges::find_if(queues, [](const VkQueueFamilyProperties& family) {
        return (family.queueFlags & both) == both;
    });
    if (fits == queues.end()) {
        throw Refusal{
            std::format("{} has no queue for graphics and compute", &properties_.deviceName[0])};
    }
    family_ = static_cast<std::uint32_t>(fits - queues.begin());
}

void Device::open(const DeviceWish& wish) {
    const float priority = 1;
    VkDeviceQueueCreateInfo queue{};
    queue.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
    queue.queueFamilyIndex = family_;
    queue.queueCount = 1;
    queue.pQueuePriorities = &priority;
    VkDeviceCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
    info.queueCreateInfoCount = 1;
    info.pQueueCreateInfos = &queue;

    chip_ = Chip::of(instance_, physical_, procAddr_, info, false);
    if (!chip_.refusal.empty()) {
        throw Refusal{chip_.refusal};
    }

    std::vector<const char*> extensions;
    for (const std::string& name : wish.extensions) {
        if (chip_.extensions.contains(name)) {
            extensions.push_back(name.c_str());
        }
    }
    info.enabledExtensionCount = static_cast<std::uint32_t>(extensions.size());
    info.ppEnabledExtensionNames = extensions.data();

    std::vector<std::vector<std::uint64_t>> chain;
    chain.reserve(wish.features.size());
    for (const FeatureSet& set : wish.features) {
        const std::size_t bytes = set.enabled.size() * sizeof(VkBool32);
        std::vector<std::uint64_t>& raw =
            chain.emplace_back((sizeof(Head) + bytes + 7) / 8, std::uint64_t{0});
        const Head head{.type = set.type, .next = const_cast<void*>(info.pNext)};
        std::memcpy(raw.data(), &head, sizeof(head));
        std::memcpy(reinterpret_cast<std::byte*>(raw.data()) + sizeof(head), set.enabled.data(),
                    bytes);
        info.pNext = raw.data();
    }
    const auto create =
        reinterpret_cast<PFN_vkCreateDevice>(procAddr_(instance_, "vkCreateDevice"));
    const VkResult made = create(physical_, &info, nullptr, &device_);
    if (made != VK_SUCCESS) {
        throw Refusal{std::format("{} lacks something the game's device had (error {})",
                                  &properties_.deviceName[0], static_cast<int>(made))};
    }
    const auto deviceCall =
        reinterpret_cast<PFN_vkGetDeviceProcAddr>(procAddr_(instance_, "vkGetDeviceProcAddr"));
#define X(name)                                                                                    \
    vk.name = reinterpret_cast<PFN_vk##name>(deviceCall(device_, "vk" #name));                     \
    if (vk.name == nullptr) {                                                                      \
        throw Refusal{"the driver has no vk" #name};                                               \
    }
    FRAME_COST_REPLAY_CALLS(X)
#undef X
    vk.GetDeviceQueue(device_, family_, 0, &queue_);
}

} // namespace frame_cost::replay
