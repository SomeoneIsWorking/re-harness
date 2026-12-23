#include "settings.hpp"

#include <cstdlib>
#include <fstream>
#include <string_view>

namespace frame_cost {
namespace {

std::filesystem::path usualFolder() {
    if (const char* given = std::getenv("FRAME_COST_DIR")) {
        return given;
    }
    const char* home = std::getenv("HOME");
    return std::filesystem::path{home == nullptr ? "/nonexistent" : home} / ".cache/frame-cost";
}

std::uint64_t hashOf(const std::string& text) {
    return std::strtoull(text.c_str(), nullptr, 16);
}

} // namespace

std::optional<Settings> Settings::forThisProgram() {
    Settings read;
    read.folder = usualFolder();
    std::ifstream file{read.folder / "settings"};
    std::string line;
    while (std::getline(file, line)) {
        const std::size_t equals = line.find('=');
        if (equals == std::string::npos) {
            continue;
        }
        const std::string key = line.substr(0, equals);
        const std::string value = line.substr(equals + 1);
        if (key == "program") {
            read.program = value;
        } else if (key == "batch") {
            read.batch = static_cast<unsigned>(std::strtoul(value.c_str(), nullptr, 10));
        } else if (key == "alternate") {
            read.alternate = value == "1";
        } else if (key == "untimed") {
            read.untimed = value == "1";
        } else if (key == "counts") {
            read.counts = value == "1";
        } else if (key == "skip") {
            read.skipped.insert(hashOf(value));
        } else if (key == "replace") {
            const std::size_t colon = value.find(':');
            if (colon != std::string::npos) {
                read.replaced[hashOf(value.substr(0, colon))] =
                    read.folder / value.substr(colon + 1);
            }
        }
    }
    std::ifstream comm{"/proc/self/comm"};
    std::string name;
    std::getline(comm, name);
    if (read.program.empty() || read.batch == 0 || !name.starts_with(read.program)) {
        return std::nullopt;
    }
    return read;
}

} // namespace frame_cost
