// What a run measures, read once from `settings` in the run's folder, one `key=value` a line. The
// folder is the one FRAME_COST_DIR names. Where the environment does not reach the game it is the
// layer's own, if that holds settings (Wine on Android), or one in the home folder (Steam).
#pragma once

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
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
    /// The game itself changes and writes the name of what it shows into the folder's file `turn`
    /// (`turns=1`); batches carry that name.
    bool turns{false};
    /// B leaves the passes untimed, so the difference is what the timing itself costs
    /// (`untimed=1`).
    bool untimed{false};
    /// Passes are told apart by their place in the frame as well (`order=1`).
    bool order{false};
    /// Shader counts of each pass too (`counts=1`); they switch off the driver's own culling.
    bool counts{false};
    /// Copies, clears and barriers outside passes are timed by the name of their call (`copies=1`).
    bool copies{false};
    /// Pictures can be asked for; the game's swapchain images are then made readable
    /// (`pictures=0` leaves them as the game wants them, which a tile-based chip may store
    /// smaller).
    bool pictures{true};
    /// Compute shaders B leaves out (`skip=HASH`).
    std::unordered_set<std::uint64_t> skipped;
    /// Compute shaders B runs from a SPIR-V file instead (`replace=HASH:FILE`, in the folder).
    std::unordered_map<std::uint64_t, std::filesystem::path> replaced;

    /// The settings for this program, or nothing when it is not the measured one.
    [[nodiscard]] static std::optional<Settings> forThisProgram();

    /// Leaves the reason why nothing is measured in the folder's file `refused`.
    void refuse(std::string_view why) const;
};

} // namespace frame_cost
