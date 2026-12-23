// What the machine says beside the timestamps: the graphics chip's clocks, temperature and power
// from amdgpu's files (0 with other drivers), and the processor time of the program's threads.
#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <unordered_map>
#include <vector>

namespace frame_cost {

struct Reading {
    double coreMhz{0};
    double memoryMhz{0};
    double celsius{0};
    double watts{0};
    double busyPercent{0};
};

class Sensors {
  public:
    /// The amdgpu card with the PCI address `domain:bus:device.function`.
    Sensors(unsigned domain, unsigned bus, unsigned device, unsigned function);

    [[nodiscard]] Reading read() const;

  private:
    std::filesystem::path card_;
    std::filesystem::path monitor_;
};

/// The processor time the program's threads used since the last look.
class Threads {
  public:
    struct Use {
        std::string name;
        int id{0};
        double milliseconds{0};
        /// It could have run and had no processor core.
        double waitedMilliseconds{0};
    };

    /// Threads that ran since the last call, the busiest first.
    [[nodiscard]] std::vector<Use> sinceLast();

  private:
    struct Total {
        std::uint64_t ran{0};
        std::uint64_t waited{0};
    };
    std::unordered_map<int, Total> totals_;
};

} // namespace frame_cost
