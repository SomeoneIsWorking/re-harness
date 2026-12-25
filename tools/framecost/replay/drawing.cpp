#include "drawing.hpp"

#include <array>
#include <memory>
#include <vector>

#include "stage.hpp"

namespace frame_cost::replay {
namespace {

std::uint32_t countOf(const auto& list) {
    return static_cast<std::uint32_t>(list.size());
}

VkRenderingAttachmentInfo attachmentOf(const Target& target, const Resources& resources) {
    VkRenderingAttachmentInfo info{};
    info.sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO;
    info.imageView = resources.view(target.view);
    info.imageLayout = target.layout;
    info.loadOp = target.load;
    info.storeOp = target.store;
    info.clearValue = target.clear;
    return info;
}

} // namespace

VkPipeline graphicsPipeline(const Device& device, const GraphicsPlan& plan, VkPipelineLayout layout,
                            const std::filesystem::path& folder) {
    std::vector<std::unique_ptr<Stage>> stages;
    std::vector<VkPipelineShaderStageCreateInfo> stageInfos;
    stages.reserve(plan.stages.size());
    stageInfos.reserve(plan.stages.size());
    for (const StagePlan& stage : plan.stages) {
        stages.push_back(std::make_unique<Stage>(device, stage, folder));
        stageInfos.push_back(stages.back()->info());
    }

    VkPipelineVertexInputDivisorStateCreateInfoEXT divisors{};
    divisors.sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_DIVISOR_STATE_CREATE_INFO_EXT;
    divisors.vertexBindingDivisorCount = countOf(plan.divisors);
    divisors.pVertexBindingDivisors = plan.divisors.data();
    VkPipelineVertexInputStateCreateInfo vertices{};
    vertices.sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO;
    vertices.pNext = plan.divisors.empty() ? nullptr : &divisors;
    vertices.vertexBindingDescriptionCount = countOf(plan.bindings);
    vertices.pVertexBindingDescriptions = plan.bindings.data();
    vertices.vertexAttributeDescriptionCount = countOf(plan.attributes);
    vertices.pVertexAttributeDescriptions = plan.attributes.data();

    VkPipelineInputAssemblyStateCreateInfo assembly{};
    assembly.sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO;
    assembly.topology = plan.topology;
    assembly.primitiveRestartEnable = plan.restart;
    VkPipelineTessellationStateCreateInfo tessellation{};
    tessellation.sType = VK_STRUCTURE_TYPE_PIPELINE_TESSELLATION_STATE_CREATE_INFO;
    tessellation.patchControlPoints = plan.patchPoints;

    VkPipelineViewportStateCreateInfo viewport{};
    viewport.sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO;
    viewport.viewportCount = plan.viewports;
    viewport.scissorCount = plan.viewports;

    VkPipelineRasterizationStateCreateInfo raster = plan.raster;
    VkPipelineRasterizationDepthClipStateCreateInfoEXT clip{};
    clip.sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_DEPTH_CLIP_STATE_CREATE_INFO_EXT;
    clip.depthClipEnable = plan.depthClip;
    // Without the extension's structure, depth is clipped where it is not clamped.
    if ((plan.depthClip == VK_TRUE) == (raster.depthClampEnable == VK_TRUE)) {
        raster.pNext = &clip;
    }
    VkDepthBiasRepresentationInfoEXT bias = plan.bias;
    if (raster.depthBiasEnable == VK_TRUE &&
        (bias.depthBiasExact == VK_TRUE ||
         bias.depthBiasRepresentation !=
             VK_DEPTH_BIAS_REPRESENTATION_LEAST_REPRESENTABLE_VALUE_FORMAT_EXT)) {
        bias.pNext = raster.pNext;
        raster.pNext = &bias;
    }

    const VkPipelineMultisampleStateCreateInfo samples{
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .pNext = nullptr,
        .flags = 0,
        .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT,
        .sampleShadingEnable = VK_FALSE,
        .minSampleShading = 0,
        .pSampleMask = &plan.sampleMask,
        .alphaToCoverageEnable = plan.alphaToCoverage,
        .alphaToOneEnable = plan.alphaToOne};

    VkPipelineColorBlendStateCreateInfo blend{};
    blend.sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO;
    blend.logicOpEnable = plan.logic;
    blend.logicOp = plan.logicOperation;
    blend.attachmentCount = countOf(plan.blends);
    blend.pAttachments = plan.blends.data();

    constexpr std::array<VkDynamicState, 4> set{VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR,
                                                VK_DYNAMIC_STATE_BLEND_CONSTANTS,
                                                VK_DYNAMIC_STATE_STENCIL_REFERENCE};
    VkPipelineDynamicStateCreateInfo dynamic{};
    dynamic.sType = VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO;
    dynamic.dynamicStateCount = countOf(set);
    dynamic.pDynamicStates = set.data();

    VkPipelineRenderingCreateInfo targets{};
    targets.sType = VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO;
    targets.colorAttachmentCount = countOf(plan.colours);
    targets.pColorAttachmentFormats = plan.colours.data();
    targets.depthAttachmentFormat = plan.depthFormat;
    targets.stencilAttachmentFormat = plan.stencilFormat;

    VkGraphicsPipelineCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO;
    info.pNext = &targets;
    info.stageCount = countOf(stageInfos);
    info.pStages = stageInfos.data();
    info.pVertexInputState = &vertices;
    info.pInputAssemblyState = &assembly;
    info.pTessellationState = plan.patchPoints == 0 ? nullptr : &tessellation;
    info.pViewportState = &viewport;
    info.pRasterizationState = &raster;
    info.pMultisampleState = &samples;
    info.pDepthStencilState = &plan.depth;
    info.pColorBlendState = &blend;
    info.pDynamicState = &dynamic;
    info.layout = layout;
    VkPipeline made = VK_NULL_HANDLE;
    must(device.vk.CreateGraphicsPipelines(device.handle(), VK_NULL_HANDLE, 1, &info, nullptr,
                                           &made),
         "build a draw's shaders");
    return made;
}

void beginRendering(const DeviceCalls& vk, VkCommandBuffer commands, const Rendering& plan,
                    const Resources& resources) {
    std::vector<VkRenderingAttachmentInfo> colours;
    colours.reserve(plan.colours.size());
    for (const Target& target : plan.colours) {
        colours.push_back(attachmentOf(target, resources));
    }
    const VkRenderingAttachmentInfo depth = attachmentOf(plan.depth, resources);
    const VkRenderingAttachmentInfo stencil = attachmentOf(plan.stencil, resources);
    VkRenderingInfo info{};
    info.sType = VK_STRUCTURE_TYPE_RENDERING_INFO;
    info.renderArea = plan.area;
    info.layerCount = plan.layers;
    info.colorAttachmentCount = countOf(colours);
    info.pColorAttachments = colours.data();
    info.pDepthAttachment = plan.depth.view == none ? nullptr : &depth;
    info.pStencilAttachment = plan.stencil.view == none ? nullptr : &stencil;
    vk.CmdBeginRendering(commands, &info);
}

void draw(const DeviceCalls& vk, VkCommandBuffer commands, const Draw& plan,
          const Resources& resources) {
    vk.CmdSetViewport(commands, 0, countOf(plan.viewports), plan.viewports.data());
    vk.CmdSetScissor(commands, 0, countOf(plan.scissors), plan.scissors.data());
    vk.CmdSetBlendConstants(commands, plan.blend.data());
    vk.CmdSetStencilReference(commands, VK_STENCIL_FACE_FRONT_BIT, plan.frontStencil);
    vk.CmdSetStencilReference(commands, VK_STENCIL_FACE_BACK_BIT, plan.backStencil);
    for (const VertexBuffer& vertices : plan.vertices) {
        const VkBuffer buffer = resources.buffer(vertices.buffer);
        vk.CmdBindVertexBuffers(commands, vertices.binding, 1, &buffer, &vertices.offset);
    }
    if (plan.indices == none) {
        vk.CmdDraw(commands, plan.count, plan.instances, plan.firstVertex, plan.firstInstance);
        return;
    }
    vk.CmdBindIndexBuffer(commands, resources.buffer(plan.indices), plan.indicesAt, plan.indexType);
    vk.CmdDrawIndexed(commands, plan.count, plan.instances, plan.firstVertex, plan.vertexOffset,
                      plan.firstInstance);
}

} // namespace frame_cost::replay
