// The chip's timestamps as time: its counter may have fewer than 64 bits and start again at zero.
#pragma once

#include <cstdint>

namespace frame_cost {

class Ticks {
  public:
    Ticks(double nanosecondsPerTick, std::uint32_t bits)
        : milliseconds_{nanosecondsPerTick / 1e6},
          mask_{bits >= 64 ? ~std::uint64_t{0} : (std::uint64_t{1} << bits) - 1} {
    }

    /// The milliseconds from the latest timestamp so far to `at`; 0 when `at` is the first, or a
    /// little earlier, as overlapping work on two queues ends.
    double since(std::uint64_t at) {
        at &= mask_;
        if (!seen_) {
            seen_ = true;
            latest_ = at;
            return 0;
        }
        if (static_cast<double>((latest_ - at) & mask_) * milliseconds_ < overlap) {
            return 0;
        }
        const std::uint64_t step = (at - latest_) & mask_;
        latest_ = at;
        return static_cast<double>(step) * milliseconds_;
    }

  private:
    /// The furthest back a timestamp may lie, in milliseconds.
    static constexpr double overlap = 1000;

    double milliseconds_;
    std::uint64_t mask_;
    std::uint64_t latest_{0};
    bool seen_{false};
};

} // namespace frame_cost
