#!/bin/sh
# Builds the AlphaClip GDExtension for Windows x86_64 (llvm-mingw clang) and copies it into the Godot project's
# addon folder. Run from Git Bash:
#     sh bindings/godot/scripts/build_godot_win64.sh [template_debug|template_release]
# template_debug is what the Godot editor and debug exports load; template_release is for release exports.
# Output: build/godot-win64-<target>/bin/libalphaclip_godot.windows.<target>.x86_64.dll
#         -> bindings/godot/project/addons/alphaclip/bin/ (git-ignored)
# Close the Godot editor first if it has the project open: it locks the loaded library.
set -eu

TARGET="${1:-template_debug}"
case "$TARGET" in
  template_debug|template_release) ;;
  *) echo "usage: $0 [template_debug|template_release]" >&2; exit 2 ;;
esac

ROOT=/e/ToolsProject/GhostReel
LLVM=/e/Tools/llvm-mingw-20261020-ucrt-x86_64/bin
export PATH="$LLVM:/e/Tools/cmake-4.4.4-windows-x86_64/bin:/e/Tools/ninja-1.13.2:$PATH"

sh "$ROOT/core/scripts/build_libvpx_win64.sh"

cd "$ROOT"
BUILD="build/godot-win64-$TARGET"
cmake -S bindings/godot -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-clang++ \
  -DGODOTCPP_TARGET="$TARGET" \
  -DAC_VPX_LIB="E:/ToolsProject/GhostReel/build/libvpx-win64/libvpx.a"
cmake --build "$BUILD" --target alphaclip_godot

DLL="$BUILD/bin/libalphaclip_godot.windows.$TARGET.x86_64.dll"
ls -l "$DLL"

# The library must be self-contained and export only the extension's entry point.
echo "--- imported DLLs ---"
"$LLVM/llvm-objdump.exe" -p "$DLL" | grep -i "DLL Name" | sort -u
echo "--- exports ---"
"$LLVM/llvm-readobj.exe" --coff-exports "$DLL" | grep -E "^\s+Name:" | sed 's/ *Name: //' | sort | tr '\n' ' '; echo

DEST="$ROOT/bindings/godot/project/addons/alphaclip/bin"
mkdir -p "$DEST"
cp "$DLL" "$DEST/"
echo "copied to $DEST"
