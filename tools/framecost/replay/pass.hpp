// The pass itself: its shaders, what each step binds, and the commands of one run.
#pragma once

#include <array>
#include <map>
#include <vector>

#include <vulkan/vulkan.h>

#include "plan.hpp"
#include "recorder.hpp"
#include "resources.hpp"
#include "vulkan.hpp"

namespace frame_cost::replay {

class Pass {
  public:
    Pass(const Device& device, const Plan& plan, const Resources& resources);

    /// One run of variant 0 (A) or 1 (B). Each step is timed where there is a recorder.
    void record(VkCommandBuffer commands, std::size_t variant, Recorder* recorder) const;

  private:
    struct Layout {
        std::vector<VkDescriptorSetLayout> sets;
        VkPipelineLayout pipeline{VK_NULL_HANDLE};
    };

    void makeLayouts();
    void makePipelines();
    void makePool();
    [[nodiscard]] std::vector<VkDescriptorSet> setsFor(const Step& step);
    void write(const std::vector<VkDescriptorSet>& sets, const Bind& bind) const;
    void bind(VkCommandBuffer commands, const Step& step,
              const std::vector<VkDescriptorSet>& sets) const;

    const Device& device_;
    const Plan& plan_;
    const Resources& resources_;
    std::map<Id, Layout> layouts_;
    std::map<Id, VkPipeline> computes_;
    std::map<Id, VkPipeline> graphics_;
    VkDescriptorPool pool_{VK_NULL_HANDLE};
    /// For each variant, the sets of each step.
    std::array<std::vector<std::vector<VkDescriptorSet>>, 2> sets_;
};

} // namespace frame_cost::replay
