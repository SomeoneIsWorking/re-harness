// What to replay, as `replay.py` writes it: one word after another, a line for each thing.
#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <map>
#include <string>
#include <vector>

#include <vulkan/vulkan.h>

#include "vulkan.hpp"

namespace frame_cost::replay {

using Id = std::uint32_t;
/// A descriptor that names nothing.
inline constexpr Id none = 0xffffffff;

struct ImagePlan {
    VkImageCreateInfo info{.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
                           .pNext = nullptr,
                           .flags = 0,
                           .imageType = VK_IMAGE_TYPE_2D,
                           .format = VK_FORMAT_UNDEFINED,
                           .extent = {},
                           .mipLevels = 1,
                           .arrayLayers = 1,
                           .samples = VK_SAMPLE_COUNT_1_BIT,
                           .tiling = VK_IMAGE_TILING_OPTIMAL,
                           .usage = 0,
                           .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
                           .queueFamilyIndexCount = 0,
                           .pQueueFamilyIndices = nullptr,
                           .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED};
    std::vector<VkFormat> viewFormats;
    VkImageLayout layout{VK_IMAGE_LAYOUT_GENERAL};
    VkImageAspectFlags aspects{0};
    /// Put back before each run, and saved after one.
    bool written{false};
    /// Where its parts lie in `file`.
    std::vector<VkBufferImageCopy> parts;
    std::string file;
    VkDeviceSize bytes{0};
};

struct BufferPlan {
    VkDeviceSize bytes{0};
    VkBufferUsageFlags usage{0};
    bool written{false};
    std::string file;
};

struct TexelPlan {
    Id buffer{none};
    VkFormat format{VK_FORMAT_UNDEFINED};
    VkDeviceSize offset{0};
    VkDeviceSize range{0};
};

struct ViewPlan {
    Id image{none};
    VkImageViewCreateInfo info{};
    VkImageUsageFlags usage{0};
};

struct SamplerPlan {
    VkSamplerCreateInfo info{};
    VkClearColorValue border{};
    VkFormat borderFormat{VK_FORMAT_UNDEFINED};
    VkSamplerReductionMode reduction{VK_SAMPLER_REDUCTION_MODE_WEIGHTED_AVERAGE};
};

struct LayoutPlan {
    struct Binding {
        std::uint32_t set{0};
        VkDescriptorSetLayoutBinding info{};
        /// The game fills only the elements it uses of an array of descriptors.
        VkDescriptorBindingFlags flags{0};
    };
    std::vector<Binding> bindings;
    std::uint32_t pushBytes{0};
    VkShaderStageFlags stages{0};
};

struct StagePlan {
    VkShaderStageFlagBits stage{VK_SHADER_STAGE_COMPUTE_BIT};
    VkPipelineShaderStageCreateFlags flags{0};
    std::string file;
    std::string entry;
    std::uint32_t subgroup{0};
    std::vector<VkSpecializationMapEntry> constants;
    std::vector<std::byte> constantData;
    /// Of VkPipelineRobustnessCreateInfo; empty where the game gave none.
    std::vector<std::uint32_t> robustness;
};

struct ComputePlan {
    Id layout{none};
    StagePlan stage;
};

/// A draw's pipeline with all that is fixed in it; what a draw sets itself is in its Step.
struct GraphicsPlan {
    Id layout{none};
    std::vector<StagePlan> stages;
    std::vector<VkVertexInputBindingDescription> bindings;
    /// Of the bindings that go on every so many instances.
    std::vector<VkVertexInputBindingDivisorDescriptionEXT> divisors;
    std::vector<VkVertexInputAttributeDescription> attributes;
    VkPrimitiveTopology topology{VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST};
    VkBool32 restart{VK_FALSE};
    std::uint32_t patchPoints{0};
    VkPipelineRasterizationStateCreateInfo raster{};
    /// The unit of its depth bias (VK_EXT_depth_bias_control).
    VkDepthBiasRepresentationInfoEXT bias{};
    VkBool32 depthClip{VK_TRUE};
    std::uint32_t viewports{1};
    std::uint32_t sampleMask{~0U};
    VkBool32 alphaToCoverage{VK_FALSE};
    VkBool32 alphaToOne{VK_FALSE};
    VkPipelineDepthStencilStateCreateInfo depth{};
    VkBool32 logic{VK_FALSE};
    VkLogicOp logicOperation{VK_LOGIC_OP_CLEAR};
    std::vector<VkPipelineColorBlendAttachmentState> blends;
    std::vector<VkFormat> colours;
    VkFormat depthFormat{VK_FORMAT_UNDEFINED};
    VkFormat stencilFormat{VK_FORMAT_UNDEFINED};
};

struct Target {
    Id view{none};
    VkImageLayout layout{VK_IMAGE_LAYOUT_GENERAL};
    VkAttachmentLoadOp load{VK_ATTACHMENT_LOAD_OP_LOAD};
    VkAttachmentStoreOp store{VK_ATTACHMENT_STORE_OP_STORE};
    VkClearValue clear{};
};

/// The start of a render pass.
struct Rendering {
    VkRect2D area{};
    std::uint32_t layers{1};
    std::vector<Target> colours;
    Target depth;
    Target stencil;
};

struct VertexBuffer {
    std::uint32_t binding{0};
    Id buffer{none};
    VkDeviceSize offset{0};
};

struct Draw {
    std::vector<VkViewport> viewports;
    std::vector<VkRect2D> scissors;
    std::array<float, 4> blend{};
    std::uint32_t frontStencil{0};
    std::uint32_t backStencil{0};
    std::vector<VertexBuffer> vertices;
    /// None for a draw without one.
    Id indices{none};
    VkDeviceSize indicesAt{0};
    VkIndexType indexType{VK_INDEX_TYPE_UINT16};
    std::uint32_t count{0};
    std::uint32_t instances{0};
    std::uint32_t firstVertex{0};
    std::int32_t vertexOffset{0};
    std::uint32_t firstInstance{0};
};

struct Bind {
    std::uint32_t set{0};
    std::uint32_t binding{0};
    std::uint32_t element{0};
    VkDescriptorType type{VK_DESCRIPTOR_TYPE_SAMPLER};
    Id resource{none};
    Id sampler{none};
    VkImageLayout layout{VK_IMAGE_LAYOUT_GENERAL};
    VkDeviceSize offset{0};
    VkDeviceSize range{0};
};

struct Move {
    Id image{none};
    VkImageLayout from{VK_IMAGE_LAYOUT_UNDEFINED};
    VkImageLayout to{VK_IMAGE_LAYOUT_UNDEFINED};
    VkImageSubresourceRange range{};
};

struct Step {
    enum class Kind : std::uint8_t {
        Skipped,
        Dispatch,
        DispatchIndirect,
        BeginRendering,
        Draw,
        EndRendering
    };
    Kind kind{Kind::Skipped};
    /// The game waited for all earlier work here.
    bool barrier{false};
    std::vector<Move> moves;
    std::uint64_t shader{0};
    std::uint32_t place{0};
    Id pipeline{none};
    std::vector<Bind> binds;
    std::vector<std::byte> push;
    std::array<std::uint32_t, 3> groups{};
    Id arguments{none};
    VkDeviceSize argumentsAt{0};
    Rendering rendering;
    Draw draw;
};

struct Plan {
    std::filesystem::path folder;
    DeviceWish device;
    std::map<Id, ImagePlan> images;
    std::map<Id, BufferPlan> buffers;
    std::map<Id, TexelPlan> texels;
    std::map<Id, ViewPlan> views;
    std::map<Id, SamplerPlan> samplers;
    std::map<Id, LayoutPlan> layouts;
    std::map<Id, ComputePlan> computes;
    std::map<Id, GraphicsPlan> graphics;
    std::array<std::vector<Step>, 2> variants;

    /// The layout of a dispatch's or a draw's pipeline.
    [[nodiscard]] Id pipelineLayout(const Step& step) const;
    [[nodiscard]] static Plan read(const std::filesystem::path& file);
};

} // namespace frame_cost::replay
