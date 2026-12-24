# frame_cost's replayer of one recorded pass, built by `frame_cost.py replay`. It times with the
# layer's own code.
cmake_minimum_required(VERSION 3.20)
project(frame_cost_replay CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

set(layer ${CMAKE_CURRENT_SOURCE_DIR}/../layer)
find_package(VulkanHeaders REQUIRED CONFIG)
add_executable(frame_cost_replay
  drawing.cpp main.cpp memory.cpp pass.cpp plan.cpp resources.cpp stage.cpp vulkan.cpp
  ${layer}/chip.cpp ${layer}/recorder.cpp ${layer}/sensors.cpp)
target_include_directories(frame_cost_replay PRIVATE ${layer})
target_compile_options(frame_cost_replay PRIVATE -Wall -Wextra -Wpedantic -Werror)
target_link_libraries(frame_cost_replay PRIVATE Vulkan::Headers ${CMAKE_DL_LIBS})
