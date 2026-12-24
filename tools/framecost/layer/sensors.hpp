// What the machine says beside the timestamps: the graphics chip's clocks, temperature and power
// from the kernel's files, and the processor time of the program's threads.
#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <unordered_map>
#include <vector>

namespace frame_cost {

/// A figure the machine does not give, or not to the game, is 0.
struct Reading {
    double coreMhz{0};
    double memoryMhz{0};
    double celsius{0};
    double watts{0};
    double busyPercent{0};
};

/// Where the chip sits on the PCI bus; all zero for one that is not on it.
struct PciAddress {
    unsigned domain{0};
    unsigned bus{0};
    unsigned device{0};
    unsigned function{0};
};

/// The kernel's folder for the card at the address.
[[nodiscard]] std::filesystem::path cardFolder(const PciAddress& address,
                                               const std::filesystem::path& system = "/sys");

/// Reads amdgpu's files for the card at the address, or else those of a phone's or tablet's chip.
class Sensors {
  public:
    explicit Sensors(const PciAddress& address, const std::filesystem::path& system = "/sys");

    [[nodiscard]] Reading read() const;

  private:
    void findAmd(const PciAddress& address, const std::filesystem::path& system);
    void findMobile(const std::filesystem::path& system);

    /// Empty where there is no such file.
    std::filesystem::path coreHertz_;
    std::filesystem::path memoryHertz_;
    std::filesystem::path memoryTable_;
    std::filesystem::path milliCelsius_;
    std::filesystem::path averageMicrowatts_;
    std::filesystem::path microwatts_;
    std::filesystem::path busyPercent_;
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
