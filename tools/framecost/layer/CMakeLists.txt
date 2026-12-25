# frame_cost's Vulkan layer, its own small project, built by `frame_cost.py build`: for this machine,
# or for Android with the NDK's toolchain file.
cmake_minimum_required(VERSION 3.20)
project(frame_cost_layer CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

add_library(frame_cost MODULE
  chip.cpp layer.cpp picture.cpp recorder.cpp settings.cpp sensors.cpp)
target_compile_options(frame_cost PRIVATE -Wall -Wextra -Wpedantic -Werror)
if(ANDROID)
  # The NDK has the Vulkan headers. Its C++ library lies in the layer, hidden from the game's.
  target_link_options(frame_cost PRIVATE -Wl,--exclude-libs,ALL -Wl,--no-undefined -s)
else()
  find_package(VulkanHeaders REQUIRED CONFIG)
  target_link_libraries(frame_cost PRIVATE Vulkan::Headers)

  # Keeps the contents of a capture on the graphics card while a pass is taken out of it.
  add_library(uploads_on_card MODULE EXCLUDE_FROM_ALL uploads_on_card.cpp)
  target_compile_options(uploads_on_card PRIVATE -Wall -Wextra -Wpedantic -Werror)
  target_link_libraries(uploads_on_card PRIVATE Vulkan::Headers)

  # A made-up driver whose passes cost known times (../tests/test_layer.py).
  add_executable(stand_in EXCLUDE_FROM_ALL stand_in.cpp sensors.cpp)
  target_compile_options(stand_in PRIVATE -Wall -Wextra -Wpedantic -Werror)
  target_link_libraries(stand_in PRIVATE Vulkan::Headers ${CMAKE_DL_LIBS})
endif()
