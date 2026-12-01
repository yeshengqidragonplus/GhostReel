# AlphaClip native plugin, Windows x86_64. Found by the engine's plugin search (cc_plugin.json two folders up).
#
# alphaclip.dll next to this file is the core's shared library with the C ABI (built with clang / llvm-mingw by
# core/scripts/build_core_win64.sh; the same binary the Unity package ships), alphaclip.lib its import library for
# MSVC (made from alphaclip.def with llvm-dlltool). Both are copied here by bindings/cocos/scripts/sync_package.sh.
# The glue source is compiled by this project with MSVC; only the C ABI crosses between the two compilers.
set(_ALPHACLIP_DIR ${CMAKE_CURRENT_LIST_DIR})

if(NOT EXISTS ${_ALPHACLIP_DIR}/alphaclip.dll OR NOT EXISTS ${_ALPHACLIP_DIR}/alphaclip.lib)
  message(FATAL_ERROR "AlphaClip: alphaclip.dll / alphaclip.lib are missing in ${_ALPHACLIP_DIR}: run bindings/cocos/scripts/sync_package.sh")
endif()

add_library(alphaclip_core SHARED IMPORTED GLOBAL)
set_target_properties(alphaclip_core PROPERTIES
  IMPORTED_LOCATION ${_ALPHACLIP_DIR}/alphaclip.dll
  IMPORTED_IMPLIB ${_ALPHACLIP_DIR}/alphaclip.lib
  INTERFACE_INCLUDE_DIRECTORIES ${_ALPHACLIP_DIR}/../../include
  INTERFACE_COMPILE_DEFINITIONS AC_USING_SHARED
)

add_library(alphaclip_cocos STATIC ${_ALPHACLIP_DIR}/../../src/alphaclip_cocos.cpp)
target_link_libraries(alphaclip_cocos PUBLIC alphaclip_core ${ENGINE_NAME})

# The executable needs the DLL next to it: the engine's own template copies every file listed in WINDOWS_DLLS there.
list(APPEND WINDOWS_DLLS ${_ALPHACLIP_DIR}/alphaclip.dll)
