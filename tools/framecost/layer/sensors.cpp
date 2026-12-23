#include "sensors.hpp"

#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <fstream>
#include <utility>

namespace frame_cost {
namespace {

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

} // namespace

Sensors::Sensors(unsigned domain, unsigned bus, unsigned device, unsigned function) {
    std::array<char, 64> address{};
    std::snprintf(address.data(), address.size(), "%04x:%02x:%02x.%x", domain, bus, device,
                  function);
    card_ = std::filesystem::path{"/sys/bus/pci/devices"} / address.data();
    std::error_code ec;
    for (const auto& entry : std::filesystem::directory_iterator{card_ / "hwmon", ec}) {
        monitor_ = entry.path();
    }
}

Reading Sensors::read() const {
    Reading now;
    now.coreMhz = number(monitor_ / "freq1_input") / 1e6;
    now.memoryMhz = chosenMhz(card_ / "pp_dpm_mclk");
    now.celsius = number(monitor_ / "temp1_input") / 1e3;
    now.watts = number(monitor_ / "power1_average") / 1e6;
    if (now.watts <= 0) {
        now.watts = number(monitor_ / "power1_input") / 1e6;
    }
    now.busyPercent = number(card_ / "gpu_busy_percent");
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
