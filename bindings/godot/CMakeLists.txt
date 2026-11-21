cmake_minimum_required(VERSION 3.22)

# The AlphaClip GDExtension for Godot 4: one shared library that holds the binding (godot-cpp) and the core
# (static, with libvpx and libwebm inside). Built by bindings/godot/scripts/build_godot_win64.sh.
#
# godot-cpp is the git submodule third_party/godot-cpp (10.0.0-stable); it generates its C++ classes from the
# interface description of the Godot version named here. An extension built for 4.7 loads in 4.7 and later.
set(GODOTCPP_API_VERSION "4.7" CACHE STRING "The Godot API version the extension is built for")
# Only the engine classes the binding uses are generated and compiled (about 30 instead of about 1000).
set(GODOTCPP_BUILD_PROFILE "${CMAKE_CURRENT_LIST_DIR}/build_profile.json" CACHE PATH "godot-cpp build profile")

project(alphaclip_godot LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

add_subdirectory(third_party/godot-cpp godot-cpp EXCLUDE_FROM_ALL)
if(MINGW)
  # godot-cpp asks every consumer to link with "-lstdc++" when the compiler is clang. llvm-mingw has libc++ only
  # (no libstdc++), so its link options are dropped here and the ones this library needs are given below.
  set_target_properties(godot-cpp PROPERTIES INTERFACE_LINK_OPTIONS "")
endif()

# The core as a static library: no command-line tool, no alphaclip.dll.
set(AC_BUILD_CLI OFF CACHE BOOL "" FORCE)
set(AC_BUILD_SHARED OFF CACHE BOOL "" FORCE)
add_subdirectory("${CMAKE_CURRENT_LIST_DIR}/../../core" core EXCLUDE_FROM_ALL)

# The Godot shaders are generated from the master sources in shaders/ at build time and compiled into the library
# as text (the playback hands them to the RenderingServer), so there is no hand-written copy that could drift.
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(AC_SHADER_DIR "${CMAKE_CURRENT_LIST_DIR}/../../shaders")
set(AC_SHADER_HEADER "${CMAKE_CURRENT_BINARY_DIR}/gen/alphaclip_godot_shaders.gen.h")
add_custom_command(
  OUTPUT "${AC_SHADER_HEADER}"
  COMMAND "${Python3_EXECUTABLE}" -I "${AC_SHADER_DIR}/generate.py" godot-header --out "${AC_SHADER_HEADER}"
  DEPENDS "${AC_SHADER_DIR}/generate.py"
          "${AC_SHADER_DIR}/alphaclip_yuv_to_rgba.frag.glsl"
          "${AC_SHADER_DIR}/alphaclip_edge.frag.glsl"
  COMMENT "Generating the Godot shaders from the master sources"
  VERBATIM)

add_library(alphaclip_godot SHARED
  src/register_types.cpp
  src/alphaclip_stream.cpp
  src/alphaclip_playback.cpp
  src/alphaclip_texture.cpp
  "${AC_SHADER_HEADER}")
target_include_directories(alphaclip_godot PRIVATE src "${CMAKE_CURRENT_BINARY_DIR}/gen")
target_link_libraries(alphaclip_godot PRIVATE godot-cpp alphaclip_core)
target_compile_options(alphaclip_godot PRIVATE -Wall -Wextra -Wno-unused-parameter)

# libalphaclip_godot.<platform>.<target>.<arch>.dll, the names alphaclip.gdextension lists.
set(AC_GODOT_ARCH "x86_64")
if(ANDROID)
  set(AC_GODOT_PLATFORM "android")
  set(AC_GODOT_ARCH "arm64")
elseif(WIN32)
  set(AC_GODOT_PLATFORM "windows")
else()
  set(AC_GODOT_PLATFORM "linux")
endif()
set_target_properties(alphaclip_godot PROPERTIES
  PREFIX "lib"
  OUTPUT_NAME "alphaclip_godot.${AC_GODOT_PLATFORM}.${GODOTCPP_TARGET}.${AC_GODOT_ARCH}"
  RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin"
  LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin"
  CXX_VISIBILITY_PRESET hidden
  VISIBILITY_INLINES_HIDDEN ON)
if(MINGW)
  # Self-contained: static libc++ / winpthreads, so the library needs no runtime DLLs next to it.
  target_link_options(alphaclip_godot PRIVATE -static -Wl,--no-undefined)
endif()
if(ANDROID)
  # Like libalphaclip.so of the Unity package: the static archives inside (libvpx, libwebm, godot-cpp) must not
  # export their symbols, and the LOAD segments are 16 KB-aligned (Google Play's page-size requirement).
  target_link_options(alphaclip_godot PRIVATE
    -Wl,--exclude-libs,ALL
    -Wl,-z,max-page-size=16384
    -Wl,-z,common-page-size=16384
    -Wl,--build-id=sha1
    -Wl,--no-undefined)
endif()
