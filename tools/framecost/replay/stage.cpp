#include "stage.hpp"

#include <format>
#include <fstream>

namespace frame_cost::replay {
namespace {

std::vector<std::uint32_t> codeOf(const std::filesystem::path& file) {
    std::ifstream in{file, std::ios::binary};
    std::error_code ec;
    const std::uintmax_t bytes = std::filesystem::file_size(file, ec);
    std::vector<std::uint32_t> code(ec ? 0 : bytes / sizeof(std::uint32_t));
    if (code.empty() || !in.read(reinterpret_cast<char*>(code.data()),
                                 static_cast<std::streamsize>(code.size() * sizeof(code[0])))) {
        throw Refusal{std::format("{} holds no shader", file.string())};
    }
    return code;
}

} // namespace

Stage::Stage(const Device& device, const StagePlan& plan, const std::filesystem::path& folder)
    : entry_{plan.entry}, constants_{plan.constants}, constantData_{plan.constantData} {
    const std::vector<std::uint32_t> code = codeOf(folder / plan.file);
    VkShaderModuleCreateInfo module{};
    module.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
    module.codeSize = code.size() * sizeof(code[0]);
    module.pCode = code.data();
    must(device.vk.CreateShaderModule(device.handle(), &module, nullptr, &info_.module),
         "read a shader");
    info_.flags = plan.flags;
    info_.stage = plan.stage;
    info_.pName = entry_.c_str();
    if (!constants_.empty()) {
        specialization_.mapEntryCount = static_cast<std::uint32_t>(constants_.size());
        specialization_.pMapEntries = constants_.data();
        specialization_.dataSize = constantData_.size();
        specialization_.pData = constantData_.data();
        info_.pSpecializationInfo = &specialization_;
    }
    if (plan.subgroup != 0) {
        if (plan.stage == VK_SHADER_STAGE_COMPUTE_BIT && !device.offersSubgroup(plan.subgroup)) {
            throw Refusal{std::format("the chip does not run {} threads as one", plan.subgroup)};
        }
        subgroup_.sType =
            VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO;
        subgroup_.requiredSubgroupSize = plan.subgroup;
        info_.pNext = &subgroup_;
    }
    if (plan.robustness.size() == 4) {
        const std::vector<std::uint32_t>& given = plan.robustness;
        robustness_.sType = VK_STRUCTURE_TYPE_PIPELINE_ROBUSTNESS_CREATE_INFO_EXT;
        robustness_.storageBuffers = static_cast<VkPipelineRobustnessBufferBehaviorEXT>(given[0]);
        robustness_.uniformBuffers = static_cast<VkPipelineRobustnessBufferBehaviorEXT>(given[1]);
        robustness_.vertexInputs = static_cast<VkPipelineRobustnessBufferBehaviorEXT>(given[2]);
        robustness_.images = static_cast<VkPipelineRobustnessImageBehaviorEXT>(given[3]);
        robustness_.pNext = const_cast<void*>(info_.pNext);
        info_.pNext = &robustness_;
    }
}

} // namespace frame_cost::replay
