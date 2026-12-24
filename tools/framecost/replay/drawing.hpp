// Render passes and the draws in them.
#pragma once

#include <filesystem>

#include <vulkan/vulkan.h>

#include "plan.hpp"
#include "resources.hpp"
#include "vulkan.hpp"

namespace frame_cost::replay {

[[nodiscard]] VkPipeline graphicsPipeline(const Device& device, const GraphicsPlan& plan,
                                          VkPipelineLayout layout,
                                          const std::filesystem::path& folder);

void beginRendering(const DeviceCalls& vk, VkCommandBuffer commands, const Rendering& plan,
                    const Resources& resources);

/// The draw itself, once its pipeline and descriptors are bound.
void draw(const DeviceCalls& vk, VkCommandBuffer commands, const Draw& plan,
          const Resources& resources);

} // namespace frame_cost::replay
