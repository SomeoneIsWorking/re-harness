// One shader stage of a pipeline.
#pragma once

#include <cstddef>
#include <filesystem>
#include <string>
#include <vector>

#include <vulkan/vulkan.h>

#include "plan.hpp"
#include "vulkan.hpp"

namespace frame_cost::replay {

/// A shader stage with all it points to, which stays where it was made.
class Stage {
  public:
    Stage(const Device& device, const StagePlan& plan, const std::filesystem::path& folder);
    ~Stage() = default;
    Stage(const Stage&) = delete;
    Stage& operator=(const Stage&) = delete;
    Stage(Stage&&) = delete;
    Stage& operator=(Stage&&) = delete;

    [[nodiscard]] const VkPipelineShaderStageCreateInfo& info() const {
        return info_;
    }

  private:
    std::string entry_;
    std::vector<VkSpecializationMapEntry> constants_;
    std::vector<std::byte> constantData_;
    VkSpecializationInfo specialization_{};
    VkPipelineShaderStageRequiredSubgroupSizeCreateInfo subgroup_{};
    VkPipelineRobustnessCreateInfoEXT robustness_{};
    VkPipelineShaderStageCreateInfo info_{.sType =
                                              VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                                          .pNext = nullptr,
                                          .flags = 0,
                                          .stage = VK_SHADER_STAGE_COMPUTE_BIT,
                                          .module = VK_NULL_HANDLE,
                                          .pName = nullptr,
                                          .pSpecializationInfo = nullptr};
};

} // namespace frame_cost::replay
