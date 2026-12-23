// What a run measures, read once from `settings` in the layer's folder: Steam and its container
// pass on no environment, a file in the home folder reaches the game. One `key=value` a line.
#pragma once

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <unordered_map>
#include <unordered_set>

namespace frame_cost {

struct Settings {
    std::filesystem::path folder;
    /// The start of the measured program's name (`program=`); every other program is left alone.
    std::string program;
    /// Frames in one batch (`batch=`).
    unsigned batch{60};
    /// Whether variant B exists (`alternate=1`): batches then take turns, A as the game is, B with
    /// the changes below.
    bool alternate{false};
    /// B leaves the passes untimed, so the difference is what the timing itself costs
    /// (`untimed=1`).
    bool untimed{false};
    /// Shader counts of each pass too (`counts=1`); they switch off the driver's own culling.
    bool counts{false};
    /// Compute shaders B leaves out (`skip=HASH`).
    std::unordered_set<std::uint64_t> skipped;
    /// Compute shaders B runs from a SPIR-V file instead (`replace=HASH:FILE`, in the folder).
    std::unordered_map<std::uint64_t, std::filesystem::path> replaced;

    /// The settings for this program, or nothing when it is not the measured one.
    [[nodiscard]] static std::optional<Settings> forThisProgram();
};

} // namespace frame_cost
