#!/bin/sh
# Copies the core's build products into the Cocos native plugin (bindings/cocos/project/native/plugins/alphaclip):
#   include/alphaclip.h                    the C header the glue is compiled against
#   windows/x86_64/alphaclip.dll + .lib    the core DLL (core/scripts/build_core_win64.sh) and an MSVC import library
#                                          made from alphaclip.def with llvm-dlltool
#   android/arm64-v8a/libalphaclip.so      the stripped core library (core/scripts/build_core_android_arm64.sh)
# They are the same binaries the Unity package gets. A missing platform is skipped with a note.
# Run from Git Bash at the repo root:  sh bindings/cocos/scripts/sync_native.sh
set -eu

ROOT=/e/ToolsProject/GhostReel
PLUGIN="$ROOT/bindings/cocos/project/native/plugins/alphaclip"
LLVM=/e/Tools/llvm-mingw-20261020-ucrt-x86_64/bin

mkdir -p "$PLUGIN/include"
cp "$ROOT/core/include/alphaclip.h" "$PLUGIN/include/alphaclip.h"
echo "header: $PLUGIN/include/alphaclip.h"

DLL="$ROOT/build/core-win64/bin/alphaclip.dll"
WIN="$PLUGIN/windows/x86_64"
if [ -f "$DLL" ]; then
  # The .def must list exactly what the DLL exports: a function added to the core has to be added there too.
  "$LLVM/llvm-readobj.exe" --coff-exports "$DLL" | sed -n 's/^ *Name: \(ac_[a-z_]*\).*$/\1/p' | sort > "$WIN/.exports.dll.txt"
  sed -n 's/^ *\(ac_[a-z_]*\) *$/\1/p' "$WIN/alphaclip.def" | sort > "$WIN/.exports.def.txt"
  if ! cmp -s "$WIN/.exports.dll.txt" "$WIN/.exports.def.txt"; then
    echo "error: alphaclip.def and the exports of $DLL differ:"; diff "$WIN/.exports.def.txt" "$WIN/.exports.dll.txt" || true
    rm -f "$WIN/.exports.dll.txt" "$WIN/.exports.def.txt"
    exit 1
  fi
  rm -f "$WIN/.exports.dll.txt" "$WIN/.exports.def.txt"
  cp "$DLL" "$WIN/alphaclip.dll"
  "$LLVM/llvm-dlltool.exe" -m i386:x86-64 -d "$WIN/alphaclip.def" -D alphaclip.dll -l "$WIN/alphaclip.lib"
  ls -l "$WIN/alphaclip.dll" "$WIN/alphaclip.lib"
else
  echo "skipped Windows: missing $DLL (run  sh core/scripts/build_core_win64.sh)"
fi

SO="$ROOT/build/core-android-arm64/libalphaclip.stripped.so"
AND="$PLUGIN/android/arm64-v8a"
if [ -f "$SO" ]; then
  cp "$SO" "$AND/libalphaclip.so"
  ls -l "$AND/libalphaclip.so"
else
  echo "skipped Android: missing $SO (run  sh core/scripts/build_core_android_arm64.sh)"
fi
