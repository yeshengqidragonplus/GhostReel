# AlphaClip native plugin, Android arm64-v8a. Found by the engine's plugin search (cc_plugin.json two folders up).
#
# libalphaclip.so next to this file is the core's shared library with the C ABI (built by
# core/scripts/build_core_android_arm64.sh, copied here by bindings/cocos/scripts/sync_package.sh; 16 KB LOAD
# alignment). The glue source is compiled by this project, with the engine's own compiler and flags.
set(_ALPHACLIP_DIR ${CMAKE_CURRENT_LIST_DIR})

if(NOT EXISTS ${_ALPHACLIP_DIR}/libalphaclip.so)
  message(FATAL_ERROR "AlphaClip: ${_ALPHACLIP_DIR}/libalphaclip.so is missing: run bindings/cocos/scripts/sync_package.sh")
endif()

add_library(alphaclip_core SHARED IMPORTED GLOBAL)
set_target_properties(alphaclip_core PROPERTIES
  IMPORTED_LOCATION ${_ALPHACLIP_DIR}/libalphaclip.so
  INTERFACE_INCLUDE_DIRECTORIES ${_ALPHACLIP_DIR}/../../include
)

add_library(alphaclip_cocos STATIC ${_ALPHACLIP_DIR}/../../src/alphaclip_cocos.cpp)
target_link_libraries(alphaclip_cocos PUBLIC alphaclip_core ${ENGINE_NAME})
