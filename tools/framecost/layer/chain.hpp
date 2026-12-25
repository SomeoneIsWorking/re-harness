// What the loader hands a layer to reach the one below it.
#pragma once

#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>

namespace frame_cost {

/// The loader's link to the next layer in a create call's chain.
template <typename Info> Info* linkIn(const void* chain, VkStructureType type) {
    for (auto* link = static_cast<const VkBaseInStructure*>(chain); link != nullptr;
         link = link->pNext) {
        auto* info = reinterpret_cast<Info*>(const_cast<VkBaseInStructure*>(link));
        if (link->sType == type && info->function == VK_LAYER_LINK_INFO) {
            return info;
        }
    }
    return nullptr;
}

} // namespace frame_cost
