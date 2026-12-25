#include "plan.hpp"

#include <bit>
#include <format>
#include <fstream>
#include <functional>
#include <unordered_map>

namespace frame_cost::replay {
namespace {

class Words {
  public:
    explicit Words(const std::filesystem::path& file) : in_{file} {
        if (!in_) {
            throw Refusal{std::format("{} cannot be read", file.string())};
        }
    }

    bool next(std::string& word) {
        return static_cast<bool>(in_ >> word);
    }
    std::string word() {
        std::string found;
        if (!(in_ >> found)) {
            throw Refusal{"the plan ends in the middle of a line"};
        }
        return found;
    }
    std::uint64_t number() {
        const std::string text = word();
        try {
            return std::stoull(text, nullptr, 0);
        } catch (const std::logic_error&) {
            throw Refusal{std::format("the plan has '{}' where a number belongs", text)};
        }
    }
    /// A 32-bit number, or any of Vulkan's enumerations and flags.
    template <typename T = std::uint32_t> T as() {
        return static_cast<T>(static_cast<std::uint32_t>(number()));
    }
    /// Written as its bits, so that it comes through unchanged.
    float real() {
        return std::bit_cast<float>(as<std::uint32_t>());
    }
    bool yes() {
        return number() != 0;
    }
    std::vector<std::byte> bytes() {
        const std::string text = word();
        std::vector<std::byte> out;
        if (text == "-") {
            return out;
        }
        out.reserve(text.size() / 2);
        for (std::size_t i = 0; i + 1 < text.size(); i += 2) {
            out.push_back(static_cast<std::byte>(std::stoul(text.substr(i, 2), nullptr, 16)));
        }
        return out;
    }

  private:
    std::ifstream in_;
};

VkImageSubresourceRange rangeOf(Words& words) {
    VkImageSubresourceRange range{};
    range.aspectMask = words.as();
    range.baseMipLevel = words.as();
    range.levelCount = words.as();
    range.baseArrayLayer = words.as();
    range.layerCount = words.as();
    return range;
}

ImagePlan imageOf(Words& words) {
    ImagePlan image;
    VkImageCreateInfo& info = image.info;
    info.flags = words.as();
    info.imageType = words.as<VkImageType>();
    info.format = words.as<VkFormat>();
    info.extent.width = words.as();
    info.extent.height = words.as();
    info.extent.depth = words.as();
    info.mipLevels = words.as();
    info.arrayLayers = words.as();
    info.samples = words.as<VkSampleCountFlagBits>();
    info.usage = words.as();
    image.aspects = words.as();
    image.layout = words.as<VkImageLayout>();
    image.written = words.yes();
    image.file = words.word();
    image.bytes = words.number();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        image.viewFormats.push_back(words.as<VkFormat>());
    }
    return image;
}

VkBufferImageCopy partOf(Words& words) {
    VkBufferImageCopy part{};
    part.bufferOffset = words.number();
    part.imageSubresource.aspectMask = words.as();
    part.imageSubresource.mipLevel = words.as();
    part.imageSubresource.baseArrayLayer = words.as();
    part.imageSubresource.layerCount = 1;
    part.imageExtent.width = words.as();
    part.imageExtent.height = words.as();
    part.imageExtent.depth = words.as();
    return part;
}

ViewPlan viewOf(Words& words) {
    ViewPlan view;
    view.image = words.as();
    view.info.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    view.info.viewType = words.as<VkImageViewType>();
    view.info.format = words.as<VkFormat>();
    view.info.components.r = words.as<VkComponentSwizzle>();
    view.info.components.g = words.as<VkComponentSwizzle>();
    view.info.components.b = words.as<VkComponentSwizzle>();
    view.info.components.a = words.as<VkComponentSwizzle>();
    view.info.subresourceRange = rangeOf(words);
    view.usage = words.as();
    return view;
}

SamplerPlan samplerOf(Words& words) {
    SamplerPlan sampler;
    VkSamplerCreateInfo& info = sampler.info;
    info.sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;
    info.flags = words.as();
    info.magFilter = words.as<VkFilter>();
    info.minFilter = words.as<VkFilter>();
    info.mipmapMode = words.as<VkSamplerMipmapMode>();
    info.addressModeU = words.as<VkSamplerAddressMode>();
    info.addressModeV = words.as<VkSamplerAddressMode>();
    info.addressModeW = words.as<VkSamplerAddressMode>();
    info.mipLodBias = words.real();
    info.anisotropyEnable = words.as();
    info.maxAnisotropy = words.real();
    info.compareEnable = words.as();
    info.compareOp = words.as<VkCompareOp>();
    info.minLod = words.real();
    info.maxLod = words.real();
    info.borderColor = words.as<VkBorderColor>();
    info.unnormalizedCoordinates = words.as();
    sampler.reduction = words.as<VkSamplerReductionMode>();
    sampler.borderFormat = words.as<VkFormat>();
    for (std::uint32_t& channel : sampler.border.uint32) {
        channel = words.as();
    }
    return sampler;
}

LayoutPlan layoutOf(Words& words) {
    LayoutPlan layout;
    layout.pushBytes = words.as();
    layout.stages = words.as();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        LayoutPlan::Binding& binding = layout.bindings.emplace_back();
        binding.set = words.as();
        binding.info.binding = words.as();
        binding.info.descriptorType = words.as<VkDescriptorType>();
        binding.info.descriptorCount = words.as();
        binding.info.stageFlags = layout.stages;
        binding.flags = words.as() == 0 ? 0 : VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT;
    }
    return layout;
}

StagePlan stageOf(Words& words) {
    StagePlan stage;
    stage.stage = words.as<VkShaderStageFlagBits>();
    stage.flags = words.as();
    stage.file = words.word();
    stage.entry = words.word();
    stage.subgroup = words.as();
    stage.constantData = words.bytes();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        VkSpecializationMapEntry& entry = stage.constants.emplace_back();
        entry.constantID = words.as();
        entry.offset = words.as();
        entry.size = words.number();
    }
    for (std::uint64_t left = words.number(); left > 0; --left) {
        stage.robustness.push_back(words.as());
    }
    return stage;
}

Bind bindOf(Words& words) {
    Bind bind;
    bind.set = words.as();
    bind.binding = words.as();
    bind.element = words.as();
    bind.type = words.as<VkDescriptorType>();
    bind.resource = words.as();
    bind.sampler = words.as();
    bind.layout = words.as<VkImageLayout>();
    bind.offset = words.number();
    bind.range = words.number();
    return bind;
}

VkStencilOpState stencilOf(Words& words) {
    VkStencilOpState face{};
    face.failOp = words.as<VkStencilOp>();
    face.passOp = words.as<VkStencilOp>();
    face.depthFailOp = words.as<VkStencilOp>();
    face.compareOp = words.as<VkCompareOp>();
    face.compareMask = words.as();
    face.writeMask = words.as();
    return face;
}

void rasterOf(Words& words, GraphicsPlan& graphics) {
    VkPipelineRasterizationStateCreateInfo& raster = graphics.raster;
    raster.sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO;
    raster.rasterizerDiscardEnable = words.as();
    raster.polygonMode = words.as<VkPolygonMode>();
    raster.cullMode = words.as();
    raster.frontFace = words.as<VkFrontFace>();
    raster.depthClampEnable = words.as();
    graphics.depthClip = words.as();
    raster.depthBiasEnable = words.as();
    raster.depthBiasConstantFactor = words.real();
    raster.depthBiasClamp = words.real();
    raster.depthBiasSlopeFactor = words.real();
    raster.lineWidth = words.real();
    graphics.bias.sType = VK_STRUCTURE_TYPE_DEPTH_BIAS_REPRESENTATION_INFO_EXT;
    graphics.bias.depthBiasRepresentation = words.as<VkDepthBiasRepresentationEXT>();
    graphics.bias.depthBiasExact = words.as();
}

void depthOf(Words& words, VkPipelineDepthStencilStateCreateInfo& depth) {
    depth.sType = VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO;
    depth.depthTestEnable = words.as();
    depth.depthWriteEnable = words.as();
    depth.depthCompareOp = words.as<VkCompareOp>();
    depth.depthBoundsTestEnable = words.as();
    depth.minDepthBounds = words.real();
    depth.maxDepthBounds = words.real();
    depth.stencilTestEnable = words.as();
    depth.front = stencilOf(words);
    depth.back = stencilOf(words);
}

VkPipelineColorBlendAttachmentState blendOf(Words& words) {
    VkPipelineColorBlendAttachmentState blend{};
    blend.blendEnable = words.as();
    blend.srcColorBlendFactor = words.as<VkBlendFactor>();
    blend.dstColorBlendFactor = words.as<VkBlendFactor>();
    blend.colorBlendOp = words.as<VkBlendOp>();
    blend.srcAlphaBlendFactor = words.as<VkBlendFactor>();
    blend.dstAlphaBlendFactor = words.as<VkBlendFactor>();
    blend.alphaBlendOp = words.as<VkBlendOp>();
    blend.colorWriteMask = words.as();
    return blend;
}

GraphicsPlan graphicsOf(Words& words) {
    GraphicsPlan graphics;
    graphics.layout = words.as();
    graphics.topology = words.as<VkPrimitiveTopology>();
    graphics.restart = words.as();
    graphics.patchPoints = words.as();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        VkVertexInputBindingDescription& binding = graphics.bindings.emplace_back();
        binding.binding = words.as();
        binding.stride = words.as();
        binding.inputRate = words.as<VkVertexInputRate>();
        const auto divisor = words.as();
        if (binding.inputRate == VK_VERTEX_INPUT_RATE_INSTANCE && divisor != 1) {
            graphics.divisors.push_back({.binding = binding.binding, .divisor = divisor});
        }
    }
    for (std::uint64_t left = words.number(); left > 0; --left) {
        VkVertexInputAttributeDescription& attribute = graphics.attributes.emplace_back();
        attribute.location = words.as();
        attribute.binding = words.as();
        attribute.format = words.as<VkFormat>();
        attribute.offset = words.as();
    }
    rasterOf(words, graphics);
    graphics.viewports = words.as();
    graphics.sampleMask = words.as();
    graphics.alphaToCoverage = words.as();
    graphics.alphaToOne = words.as();
    depthOf(words, graphics.depth);
    graphics.logic = words.as();
    graphics.logicOperation = words.as<VkLogicOp>();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        graphics.blends.push_back(blendOf(words));
    }
    for (std::uint64_t left = words.number(); left > 0; --left) {
        graphics.colours.push_back(words.as<VkFormat>());
    }
    graphics.depthFormat = words.as<VkFormat>();
    graphics.stencilFormat = words.as<VkFormat>();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        graphics.stages.push_back(stageOf(words));
    }
    return graphics;
}

VkRect2D areaOf(Words& words) {
    VkRect2D area{};
    area.offset.x = words.as<std::int32_t>();
    area.offset.y = words.as<std::int32_t>();
    area.extent.width = words.as();
    area.extent.height = words.as();
    return area;
}

Target targetOf(Words& words) {
    Target target;
    target.view = words.as();
    target.layout = words.as<VkImageLayout>();
    target.load = words.as<VkAttachmentLoadOp>();
    target.store = words.as<VkAttachmentStoreOp>();
    for (std::uint32_t& channel : target.clear.color.uint32) {
        channel = words.as();
    }
    return target;
}

Rendering renderingOf(Words& words) {
    Rendering rendering;
    rendering.area = areaOf(words);
    rendering.layers = words.as();
    for (std::uint64_t left = words.number(); left > 0; --left) {
        rendering.colours.push_back(targetOf(words));
    }
    rendering.depth = targetOf(words);
    rendering.stencil = targetOf(words);
    return rendering;
}

/// The lines that say how a draw is made; false for any other.
bool amendDraw(Draw& draw, const std::string& what, Words& words) {
    if (what == "viewport") {
        VkViewport& viewport = draw.viewports.emplace_back();
        viewport.x = words.real();
        viewport.y = words.real();
        viewport.width = words.real();
        viewport.height = words.real();
        viewport.minDepth = words.real();
        viewport.maxDepth = words.real();
        draw.scissors.push_back(areaOf(words));
    } else if (what == "constants") {
        for (float& channel : draw.blend) {
            channel = words.real();
        }
        draw.frontStencil = words.as();
        draw.backStencil = words.as();
    } else if (what == "vertices") {
        VertexBuffer& vertices = draw.vertices.emplace_back();
        vertices.binding = words.as();
        vertices.buffer = words.as();
        vertices.offset = words.number();
    } else if (what == "indices") {
        draw.indices = words.as();
        draw.indicesAt = words.number();
        draw.indexType = words.as<VkIndexType>();
    } else {
        return false;
    }
    return true;
}

/// The lines that belong to the step begun last.
void amend(Step& step, const std::string& what, Words& words) {
    if (what == "barrier") {
        step.barrier = true;
    } else if (what == "move") {
        Move& move = step.moves.emplace_back();
        move.image = words.as();
        move.from = words.as<VkImageLayout>();
        move.to = words.as<VkImageLayout>();
        move.range = rangeOf(words);
    } else if (what == "bind") {
        step.binds.push_back(bindOf(words));
    } else if (what == "push") {
        step.push = words.bytes();
    } else if (what == "dispatch") {
        step.kind = Step::Kind::Dispatch;
        step.pipeline = words.as();
        for (std::uint32_t& count : step.groups) {
            count = words.as();
        }
    } else if (what == "dispatch-indirect") {
        step.kind = Step::Kind::DispatchIndirect;
        step.pipeline = words.as();
        step.arguments = words.as();
        step.argumentsAt = words.number();
    } else if (what == "begin") {
        step.kind = Step::Kind::BeginRendering;
        step.rendering = renderingOf(words);
    } else if (what == "end") {
        step.kind = Step::Kind::EndRendering;
    } else if (what == "draw") {
        step.kind = Step::Kind::Draw;
        step.pipeline = words.as();
        step.draw.count = words.as();
        step.draw.instances = words.as();
        step.draw.firstVertex = words.as();
        step.draw.vertexOffset = words.as<std::int32_t>();
        step.draw.firstInstance = words.as();
    } else if (!amendDraw(step.draw, what, words)) {
        throw Refusal{std::format("the plan has an unknown line '{}'", what)};
    }
}

} // namespace

Id Plan::pipelineLayout(const Step& step) const {
    return step.kind == Step::Kind::Draw ? graphics.at(step.pipeline).layout
                                         : computes.at(step.pipeline).layout;
}

Plan Plan::read(const std::filesystem::path& file) {
    Plan plan;
    plan.folder = file.parent_path();
    Words words{file};
    std::vector<Step>* steps = nullptr;

    const std::unordered_map<std::string, std::function<void()>> lines{
        {"chip",
         [&] {
             plan.device.vendor = words.as();
             plan.device.device = words.as();
         }},
        {"extension",
         [&] {
             plan.device.extensions.push_back(words.word());
         }},
        {"features",
         [&] {
             FeatureSet& set = plan.device.features.emplace_back();
             set.type = words.as();
             for (std::uint64_t left = words.number(); left > 0; --left) {
                 set.enabled.push_back(words.as());
             }
         }},
        {"image",
         [&] {
             const Id id = words.as();
             plan.images.emplace(id, imageOf(words));
         }},
        {"part",
         [&] {
             ImagePlan& image = plan.images.at(words.as());
             image.parts.push_back(partOf(words));
         }},
        {"buffer",
         [&] {
             BufferPlan& buffer = plan.buffers[words.as()];
             buffer.bytes = words.number();
             buffer.usage = words.as();
             buffer.written = words.yes();
             buffer.file = words.word();
         }},
        {"texels",
         [&] {
             TexelPlan& texels = plan.texels[words.as()];
             texels.buffer = words.as();
             texels.format = words.as<VkFormat>();
             texels.offset = words.number();
             texels.range = words.number();
         }},
        {"view",
         [&] {
             const Id id = words.as();
             plan.views.emplace(id, viewOf(words));
         }},
        {"sampler",
         [&] {
             const Id id = words.as();
             plan.samplers.emplace(id, samplerOf(words));
         }},
        {"layout",
         [&] {
             const Id id = words.as();
             plan.layouts.emplace(id, layoutOf(words));
         }},
        {"compute",
         [&] {
             ComputePlan& compute = plan.computes[words.as()];
             compute.layout = words.as();
             compute.stage = stageOf(words);
         }},
        {"graphics",
         [&] {
             const Id id = words.as();
             plan.graphics.emplace(id, graphicsOf(words));
         }},
        {"variant",
         [&] {
             steps = &plan.variants.at(words.as());
         }},
        {"step",
         [&] {
             if (steps == nullptr) {
                 throw Refusal{"the plan has a step outside a variant"};
             }
             Step& step = steps->emplace_back();
             step.shader = words.number();
             step.place = words.as();
         }},
    };
    std::string what;
    while (words.next(what)) {
        if (const auto line = lines.find(what); line != lines.end()) {
            line->second();
        } else if (steps != nullptr && !steps->empty()) {
            amend(steps->back(), what, words);
        } else {
            throw Refusal{std::format("the plan has an unknown line '{}'", what)};
        }
    }
    return plan;
}

} // namespace frame_cost::replay
