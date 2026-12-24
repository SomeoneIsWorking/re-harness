#include "memory.hpp"

#include <algorithm>
#include <charconv>
#include <filesystem>
#include <format>
#include <fstream>
#include <map>
#include <optional>
#include <string>

#include "sensors.hpp"

namespace frame_cost::replay {
namespace {

/// What the driver itself takes beside the pass: queues, shaders, timestamps.
constexpr std::uint64_t driverShare = 100'000'000;

std::string megabytes(std::uint64_t bytes) {
    return std::format("{} MB", bytes / 1'000'000);
}

std::optional<std::uint64_t> number(const std::filesystem::path& file) {
    std::ifstream in{file};
    std::uint64_t value = 0;
    return in >> value ? std::optional{value} : std::nullopt;
}

/// The value of a line `name: 123 kB` in one of the kernel's files, in bytes; 0 without one.
std::uint64_t kilobytes(const std::filesystem::path& file, const std::string& name) {
    std::ifstream in{file};
    std::string line;
    while (std::getline(in, line)) {
        if (line.starts_with(name)) {
            const std::size_t digit = line.find_first_of("0123456789", name.size());
            std::uint64_t value = 0;
            if (digit != std::string::npos) {
                std::from_chars(line.data() + digit, line.data() + line.size(), value);
            }
            return value * 1024;
        }
    }
    return 0;
}

} // namespace

void checkFree(const Device& device) {
    std::uint64_t free = 0;
    const char* what = "graphics memory";
    if (device.properties().deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU) {
        free = kilobytes("/proc/meminfo", "MemAvailable:");
        what = "main memory, which this software driver draws in,";
    } else {
        const std::filesystem::path card = cardFolder(device.chip().address);
        const auto total = number(card / "mem_info_vram_total");
        const auto used = number(card / "mem_info_vram_used");
        if (!total || !used) {
            throw Refusal{std::format("{} does not say how much graphics memory is free",
                                      &device.properties().deviceName[0])};
        }
        free = *total - std::min(*total, *used);
    }
    if (free < memoryLimit) {
        throw Refusal{std::format("a replay needs {} of {} free, and {} are",
                                  megabytes(memoryLimit), what, megabytes(free))};
    }
}

Footprint footprint() {
    Footprint found{.graphicsBytes = 0, .mainBytes = kilobytes("/proc/self/status", "VmHWM:")};
    // One client of the driver may hold several files, each of which tells the whole.
    std::map<std::uint64_t, std::uint64_t> clients;
    std::error_code ec;
    for (const auto& entry : std::filesystem::directory_iterator{"/proc/self/fdinfo", ec}) {
        const std::uint64_t held = kilobytes(entry.path(), "drm-memory-vram:");
        const std::uint64_t client = kilobytes(entry.path(), "drm-client-id:");
        if (held != 0) {
            clients[client] = held;
        }
    }
    for (const auto& [client, held] : clients) {
        found.graphicsBytes += held;
    }
    return found;
}

void Memory::checkTotal(std::uint64_t bytes) {
    if (bytes + driverShare > memoryLimit) {
        throw Refusal{std::format("the pass reads and writes {}, more than a replay may take ({})",
                                  megabytes(bytes), megabytes(memoryLimit - driverShare))};
    }
}

std::uint32_t Memory::typeOf(std::uint32_t allowed, bool shared) const {
    constexpr VkMemoryPropertyFlags coherent =
        VkMemoryPropertyFlags{VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT} |
        VkMemoryPropertyFlags{VK_MEMORY_PROPERTY_HOST_COHERENT_BIT};
    const std::vector<VkMemoryPropertyFlags> wishes =
        shared ? std::vector<VkMemoryPropertyFlags>{coherent | VK_MEMORY_PROPERTY_HOST_CACHED_BIT,
                                                    coherent}
               : std::vector<VkMemoryPropertyFlags>{VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 0};
    const VkPhysicalDeviceMemoryProperties& memory = device_.memory();
    for (const VkMemoryPropertyFlags wish : wishes) {
        for (std::uint32_t i = 0; i < memory.memoryTypeCount; ++i) {
            if ((allowed >> i & 1U) != 0 && (memory.memoryTypes[i].propertyFlags & wish) == wish) {
                return i;
            }
        }
    }
    throw Refusal{"the driver has no memory of the kind the pass needs"};
}

VkDeviceMemory Memory::take(const VkMemoryRequirements& wanted, bool shared) {
    checkTotal(taken_ + wanted.size);
    VkMemoryAllocateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
    info.allocationSize = wanted.size;
    info.memoryTypeIndex = typeOf(wanted.memoryTypeBits, shared);
    VkDeviceMemory made = VK_NULL_HANDLE;
    must(device_.vk.AllocateMemory(device_.handle(), &info, nullptr, &made), "give memory");
    taken_ += wanted.size;
    return made;
}

} // namespace frame_cost::replay
