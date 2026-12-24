#include "pass.hpp"

#include <algorithm>
#include <unordered_map>

#include "drawing.hpp"
#include "stage.hpp"

namespace frame_cost::replay {
namespace {

bool bindsPipeline(const Step& step) {
    return step.kind == Step::Kind::Dispatch || step.kind == Step::Kind::DispatchIndirect ||
           step.kind == Step::Kind::Draw;
}

/// A step's name in the report: a dispatch by its shader, a render pass as the layer names it.
Work workOf(const Step& step, const Plan& plan) {
    if (step.kind != Step::Kind::BeginRendering) {
        return {.kind = Work::Kind::Compute, .shader = step.shader, .place = step.place};
    }
    const Rendering& rendering = step.rendering;
    Work work{.kind = Work::Kind::Pass,
              .width = rendering.area.extent.width,
              .height = rendering.area.extent.height,
              .layers = rendering.layers,
              .depth = rendering.depth.view != none,
              .place = step.place};
    for (const Target& colour : rendering.colours) {
        if (colour.view != none && work.colours++ == 0) {
            work.format = static_cast<std::uint32_t>(plan.views.at(colour.view).info.format);
        }
    }
    return work;
}

} // namespace

Pass::Pass(const Device& device, const Plan& plan, const Resources& resources)
    : device_{device}, plan_{plan}, resources_{resources} {
    makeLayouts();
    makePipelines();
    makePool();
    for (std::size_t variant = 0; variant < plan_.variants.size(); ++variant) {
        for (const Step& step : plan_.variants[variant]) {
            sets_[variant].push_back(setsFor(step));
        }
    }
}

void Pass::makeLayouts() {
    for (const auto& [id, plan] : plan_.layouts) {
        std::vector<std::vector<VkDescriptorSetLayoutBinding>> sets;
        for (const LayoutPlan::Binding& binding : plan.bindings) {
            sets.resize(std::max<std::size_t>(sets.size(), binding.set + std::size_t{1}));
            sets[binding.set].push_back(binding.info);
        }
        Layout& made = layouts_[id];
        for (const std::vector<VkDescriptorSetLayoutBinding>& bindings : sets) {
            // The game fills only the elements it uses of an array of descriptors.
            std::vector<VkDescriptorBindingFlags> flags;
            flags.reserve(bindings.size());
            for (const VkDescriptorSetLayoutBinding& binding : bindings) {
                flags.push_back(
                    binding.descriptorCount > 1 ? VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT : 0);
            }
            VkDescriptorSetLayoutBindingFlagsCreateInfo flagged{};
            flagged.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO;
            flagged.bindingCount = static_cast<std::uint32_t>(flags.size());
            flagged.pBindingFlags = flags.data();
            VkDescriptorSetLayoutCreateInfo info{};
            info.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
            if (std::ranges::any_of(flags, [](VkDescriptorBindingFlags flag) {
                    return flag != 0;
                })) {
                info.pNext = &flagged;
            }
            info.bindingCount = static_cast<std::uint32_t>(bindings.size());
            info.pBindings = bindings.data();
            must(device_.vk.CreateDescriptorSetLayout(device_.handle(), &info, nullptr,
                                                      &made.sets.emplace_back()),
                 "make a descriptor set layout");
        }
        const VkPushConstantRange push{
            .stageFlags = plan.stages, .offset = 0, .size = plan.pushBytes};
        VkPipelineLayoutCreateInfo info{};
        info.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
        info.setLayoutCount = static_cast<std::uint32_t>(made.sets.size());
        info.pSetLayouts = made.sets.data();
        info.pushConstantRangeCount = plan.pushBytes == 0 ? 0 : 1;
        info.pPushConstantRanges = &push;
        must(device_.vk.CreatePipelineLayout(device_.handle(), &info, nullptr, &made.pipeline),
             "make a pipeline layout");
    }
}

void Pass::makePipelines() {
    for (const auto& [id, plan] : plan_.computes) {
        const Stage stage{device_, plan.stage, plan_.folder};
        const VkComputePipelineCreateInfo info{.sType =
                                                   VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
                                               .pNext = nullptr,
                                               .flags = 0,
                                               .stage = stage.info(),
                                               .layout = layouts_.at(plan.layout).pipeline,
                                               .basePipelineHandle = VK_NULL_HANDLE,
                                               .basePipelineIndex = -1};
        must(device_.vk.CreateComputePipelines(device_.handle(), VK_NULL_HANDLE, 1, &info, nullptr,
                                               &computes_[id]),
             "build a compute shader");
    }
    for (const auto& [id, plan] : plan_.graphics) {
        graphics_[id] =
            graphicsPipeline(device_, plan, layouts_.at(plan.layout).pipeline, plan_.folder);
    }
}

void Pass::makePool() {
    std::unordered_map<VkDescriptorType, std::uint32_t> counts;
    std::uint32_t sets = 0;
    for (const std::vector<Step>& steps : plan_.variants) {
        for (const Step& step : steps) {
            if (!bindsPipeline(step)) {
                continue;
            }
            const Id layout = plan_.pipelineLayout(step);
            sets += static_cast<std::uint32_t>(layouts_.at(layout).sets.size());
            for (const LayoutPlan::Binding& binding : plan_.layouts.at(layout).bindings) {
                counts[binding.info.descriptorType] += binding.info.descriptorCount;
            }
        }
    }
    if (sets == 0) {
        return;
    }
    std::vector<VkDescriptorPoolSize> sizes;
    sizes.reserve(counts.size());
    for (const auto& [type, count] : counts) {
        sizes.push_back({.type = type, .descriptorCount = count});
    }
    VkDescriptorPoolCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
    info.maxSets = sets;
    info.poolSizeCount = static_cast<std::uint32_t>(sizes.size());
    info.pPoolSizes = sizes.data();
    must(device_.vk.CreateDescriptorPool(device_.handle(), &info, nullptr, &pool_),
         "make a descriptor pool");
}

std::vector<VkDescriptorSet> Pass::setsFor(const Step& step) {
    if (!bindsPipeline(step)) {
        return {};
    }
    const Layout& layout = layouts_.at(plan_.pipelineLayout(step));
    std::vector<VkDescriptorSet> sets(layout.sets.size());
    if (sets.empty()) {
        return sets;
    }
    VkDescriptorSetAllocateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
    info.descriptorPool = pool_;
    info.descriptorSetCount = static_cast<std::uint32_t>(sets.size());
    info.pSetLayouts = layout.sets.data();
    must(device_.vk.AllocateDescriptorSets(device_.handle(), &info, sets.data()),
         "make descriptor sets");
    for (const Bind& bind : step.binds) {
        write(sets, bind);
    }
    return sets;
}

void Pass::write(const std::vector<VkDescriptorSet>& sets, const Bind& bind) const {
    VkDescriptorImageInfo image{};
    VkDescriptorBufferInfo buffer{};
    VkBufferView texels = VK_NULL_HANDLE;
    VkWriteDescriptorSet info{};
    info.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
    info.dstSet = sets.at(bind.set);
    info.dstBinding = bind.binding;
    info.dstArrayElement = bind.element;
    info.descriptorCount = 1;
    info.descriptorType = bind.type;
    switch (bind.type) {
    case VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER:
    case VK_DESCRIPTOR_TYPE_STORAGE_BUFFER:
        buffer.buffer = resources_.buffer(bind.resource);
        buffer.offset = bind.offset;
        buffer.range = bind.resource == none ? VK_WHOLE_SIZE : bind.range;
        info.pBufferInfo = &buffer;
        break;
    case VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER:
    case VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER:
        texels = resources_.texels(bind.resource);
        info.pTexelBufferView = &texels;
        break;
    default:
        image.imageView = resources_.view(bind.resource);
        image.sampler = resources_.sampler(bind.sampler);
        image.imageLayout = bind.layout;
        info.pImageInfo = &image;
        break;
    }
    device_.vk.UpdateDescriptorSets(device_.handle(), 1, &info, 0, nullptr);
}

void Pass::bind(VkCommandBuffer commands, const Step& step,
                const std::vector<VkDescriptorSet>& sets) const {
    const DeviceCalls& vk = device_.vk;
    const bool draws = step.kind == Step::Kind::Draw;
    const VkPipelineBindPoint point =
        draws ? VK_PIPELINE_BIND_POINT_GRAPHICS : VK_PIPELINE_BIND_POINT_COMPUTE;
    const Id layoutId = plan_.pipelineLayout(step);
    const VkPipelineLayout layout = layouts_.at(layoutId).pipeline;
    vk.CmdBindPipeline(commands, point, (draws ? graphics_ : computes_).at(step.pipeline));
    if (!sets.empty()) {
        vk.CmdBindDescriptorSets(commands, point, layout, 0,
                                 static_cast<std::uint32_t>(sets.size()), sets.data(), 0, nullptr);
    }
    if (!step.push.empty()) {
        vk.CmdPushConstants(commands, layout, plan_.layouts.at(layoutId).stages, 0,
                            static_cast<std::uint32_t>(step.push.size()), step.push.data());
    }
}

void Pass::record(VkCommandBuffer commands, std::size_t variant, Recorder* recorder) const {
    const DeviceCalls& vk = device_.vk;
    const std::vector<Step>& steps = plan_.variants.at(variant);
    // All draws of a render pass are one work, as in the layer.
    bool drawing = false;
    for (std::size_t i = 0; i < steps.size(); ++i) {
        const Step& step = steps[i];
        if (step.barrier) {
            settle(vk, commands);
        }
        for (const Move& move : step.moves) {
            changeLayout(vk, commands, resources_.image(move.image), move.from, move.to,
                         move.range);
        }
        if (bindsPipeline(step)) {
            bind(commands, step, sets_.at(variant)[i]);
        }
        if (recorder != nullptr && !drawing) {
            recorder->startWork(commands, recorder->idOf(workOf(step, plan_)));
        }
        switch (step.kind) {
        case Step::Kind::Skipped:
            break;
        case Step::Kind::Dispatch:
            vk.CmdDispatch(commands, step.groups[0], step.groups[1], step.groups[2]);
            break;
        case Step::Kind::DispatchIndirect:
            vk.CmdDispatchIndirect(commands, resources_.buffer(step.arguments), step.argumentsAt);
            break;
        case Step::Kind::BeginRendering:
            beginRendering(vk, commands, step.rendering, resources_);
            drawing = true;
            break;
        case Step::Kind::Draw:
            draw(vk, commands, step.draw, resources_);
            if (recorder != nullptr) {
                recorder->draws(commands, 1, std::uint64_t{step.draw.count} * step.draw.instances);
            }
            break;
        case Step::Kind::EndRendering:
            vk.CmdEndRendering(commands);
            drawing = false;
            break;
        }
        if (recorder != nullptr && !drawing) {
            recorder->endWork(commands);
        }
    }
}

} // namespace frame_cost::replay
