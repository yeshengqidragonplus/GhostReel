#!/bin/sh
# Cross-compiles the AlphaClip GDExtension for Android arm64-v8a with the NDK in the SDK (NDK r30).
# Run from Git Bash:  sh bindings/godot/scripts/build_godot_android_arm64.sh [template_debug|template_release]
# Output: build/godot-android-arm64-<target>/bin/libalphaclip_godot.android.<target>.arm64.so
#
# COMPILED ONLY (M8): it has never been loaded by Godot on a device. Godot's Android export templates are not
# installed, and alphaclip.gdextension does not list this library yet.
# android-24 is an arbitrary value, as in core/scripts/build_core_android_arm64.sh.
set -eu

TARGET="${1:-template_debug}"
case "$TARGET" in
  template_debug|template_release) ;;
  *) echo "usage: $0 [template_debug|template_release]" >&2; exit 2 ;;
esac

ROOT=/e/ToolsProject/GhostReel
NDK="${ANDROID_NDK:-E:/AndroidSDK/ndk/30.0.16248370}"
API="${ANDROID_API:-24}"
export PATH="/e/Tools/cmake-4.4.4-windows-x86_64/bin:/e/Tools/ninja-1.13.2:$PATH"

sh "$ROOT/core/scripts/build_libvpx_android_arm64.sh"

cd "$ROOT"
OUT="build/godot-android-arm64-$TARGET"
cmake -S bindings/godot -B "$OUT" -G Ninja \
    -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI=arm64-v8a \
    -DANDROID_PLATFORM="android-$API" \
    -DANDROID_STL=c++_static \
    -DCMAKE_BUILD_TYPE=Release \
    -DGODOTCPP_TARGET="$TARGET" \
    -DAC_VPX_LIB="E:/ToolsProject/GhostReel/build/libvpx-android-arm64/libvpx.a"
cmake --build "$OUT" --target alphaclip_godot

BIN="$NDK/toolchains/llvm/prebuilt/windows-x86_64/bin"
SO="$OUT/bin/libalphaclip_godot.android.$TARGET.arm64.so"
ls -l "$SO"
"$BIN/llvm-readelf.exe" -h "$SO" | grep -E 'Machine|Type'
"$BIN/llvm-readelf.exe" -lW "$SO" | grep -E 'LOAD'
"$BIN/llvm-readelf.exe" -dW "$SO" | grep -E 'NEEDED|SONAME'
echo "exported symbols:"
"$BIN/llvm-nm.exe" -D --defined-only "$SO" | awk '{print "  " $3}' | sort
"$BIN/llvm-strip.exe" --strip-unneeded -o "$OUT/bin/libalphaclip_godot.android.$TARGET.arm64.stripped.so" "$SO"
ls -l "$OUT/bin/libalphaclip_godot.android.$TARGET.arm64.stripped.so"
