# frame_cost's Vulkan layer, its own small project, built by `frame_cost.py build`.
cmake_minimum_required(VERSION 3.20)
project(frame_cost_layer CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(VulkanHeaders REQUIRED CONFIG)

add_library(frame_cost MODULE layer.cpp picture.cpp recorder.cpp settings.cpp sensors.cpp)
target_compile_options(frame_cost PRIVATE -Wall -Wextra -Wpedantic -Werror)
target_link_libraries(frame_cost PRIVATE Vulkan::Headers)
