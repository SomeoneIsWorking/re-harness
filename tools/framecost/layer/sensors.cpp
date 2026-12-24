#include "sensors.hpp"

#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <fstream>
#include <utility>

namespace frame_cost {
namespace {

/// The number a file starts with; 0 when it cannot be read.
double number(const std::filesystem::path& file) {
    std::ifstream in{file};
    double value = 0;
    in >> value;
    return in ? value : 0;
}

/// The clock marked `*` in a `pp_dpm_*` table, where hwmon has no memory clock (an APU).
double chosenMhz(const std::filesystem::path& file) {
    std::ifstream in{file};
    std::string line;
    while (std::getline(in, line)) {
        const std::size_t colon = line.find(':');
        if (line.ends_with('*') && colon != std::string::npos) {
            return std::strtod(line.c_str() + colon + 1, nullptr);
        }
    }
    return 0;
}

bool has(const std::string& name, const char* part) {
    return name.find(part) != std::string::npos;
}

} // namespace

std::filesystem::path cardFolder(const PciAddress& address, const std::filesystem::path& system) {
    std::array<char, 64> name{};
    std::snprintf(name.data(), name.size(), "%04x:%02x:%02x.%x", address.domain, address.bus,
                  address.device, address.function);
    return system / "bus/pci/devices" / name.data();
}

Sensors::Sensors(const PciAddress& address, const std::filesystem::path& system) {
    findAmd(address, system);
    if (coreHertz_.empty() && busyPercent_.empty()) {
        findMobile(system);
    }
}

void Sensors::findAmd(const PciAddress& address, const std::filesystem::path& system) {
    const std::filesystem::path card = cardFolder(address, system);
    std::error_code ec;
    if (std::filesystem::exists(card / "gpu_busy_percent", ec)) {
        busyPercent_ = card / "gpu_busy_percent";
        memoryTable_ = card / "pp_dpm_mclk";
    }
    for (const auto& entry : std::filesystem::directory_iterator{card / "hwmon", ec}) {
        coreHertz_ = entry.path() / "freq1_input";
        milliCelsius_ = entry.path() / "temp1_input";
        averageMicrowatts_ = entry.path() / "power1_average";
        microwatts_ = entry.path() / "power1_input";
    }
}

/// Drivers name their files as they like; an app may be denied them one by one, or their folder.
void Sensors::findMobile(const std::filesystem::path& system) {
    const std::filesystem::path adreno = system / "class/kgsl/kgsl-3d0";
    const std::filesystem::path clocks = system / "class/devfreq";
    busyPercent_ = adreno / "gpu_busy_percentage";
    std::error_code ec;
    for (const std::filesystem::path& known :
         {adreno / "devfreq/cur_freq", clocks / "gpufreq/cur_freq"}) {
        if (coreHertz_.empty() && number(known) > 0) {
            coreHertz_ = known;
        }
    }
    for (const auto& entry : std::filesystem::directory_iterator{clocks, ec}) {
        const std::string name = entry.path().filename().string();
        if (coreHertz_.empty() && (has(name, "gpu") || has(name, "mali"))) {
            coreHertz_ = entry.path() / "cur_freq";
        } else if (memoryHertz_.empty() && has(name, "ddr")) {
            memoryHertz_ = entry.path() / "cur_freq";
        }
    }
    for (const auto& entry : std::filesystem::directory_iterator{system / "class/thermal", ec}) {
        std::ifstream type{entry.path() / "type"};
        std::string name;
        if (milliCelsius_.empty() && std::getline(type, name) &&
            (has(name, "gpu") || has(name, "GPU"))) {
            milliCelsius_ = entry.path() / "temp";
        }
    }
}

Reading Sensors::read() const {
    Reading now{.coreMhz = number(coreHertz_) / 1e6,
                .memoryMhz =
                    memoryTable_.empty() ? number(memoryHertz_) / 1e6 : chosenMhz(memoryTable_),
                .celsius = number(milliCelsius_) / 1e3,
                .watts = number(averageMicrowatts_) / 1e6,
                .busyPercent = number(busyPercent_)};
    if (now.watts <= 0) {
        now.watts = number(microwatts_) / 1e6;
    }
    return now;
}

std::vector<Threads::Use> Threads::sinceLast() {
    std::vector<Use> ran;
    std::error_code ec;
    for (const auto& entry : std::filesystem::directory_iterator{"/proc/self/task", ec}) {
        const std::string task = entry.path().filename().string();
        int id = 0;
        std::from_chars(task.data(), task.data() + task.size(), id);
        std::ifstream file{entry.path() / "schedstat"};
        Total now;
        if (!(file >> now.ran >> now.waited)) {
            continue;
        }
        const auto [known, isNew] = totals_.try_emplace(id, now);
        const Total before = std::exchange(known->second, now);
        if (isNew || now.ran == before.ran) {
            continue;
        }
        std::ifstream comm{entry.path() / "comm"};
        Use use{.name = {},
                .id = id,
                .milliseconds = static_cast<double>(now.ran - before.ran) / 1e6,
                .waitedMilliseconds = static_cast<double>(now.waited - before.waited) / 1e6};
        std::getline(comm, use.name);
        std::erase_if(use.name, [](char c) {
            return c == '"' || c == '\\' || static_cast<unsigned char>(c) < ' ';
        });
        ran.push_back(std::move(use));
    }
    std::ranges::sort(ran, std::greater{}, &Use::milliseconds);
    return ran;
}

} // namespace frame_cost
