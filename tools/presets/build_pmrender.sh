#!/usr/bin/env bash
# Build libprojectM 4 (current upstream) into ~/.cache/milkdrop-test and compile
# tools/presets/pmrender against it. Needs git, cmake, a C/C++ compiler, SDL2 and GL headers.
set -euo pipefail
ROOT=$HOME/.cache/milkdrop-test
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$ROOT"
if [ ! -d "$ROOT/projectm" ]; then
  git clone --depth 1 --recurse-submodules https://github.com/projectM-visualizer/projectm.git "$ROOT/projectm"
fi
if [ ! -f "$ROOT/install/lib64/libprojectM-4.so" ]; then
  cmake -S "$ROOT/projectm" -B "$ROOT/projectm/build" -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$ROOT/install" -DBUILD_TESTING=OFF -DENABLE_PLAYLIST=OFF
  cmake --build "$ROOT/projectm/build" -j"$(nproc)"
  cmake --install "$ROOT/projectm/build"
fi
cc -O2 -o "$ROOT/pmrender" "$HERE/pmrender.c" -I"$ROOT/install/include" \
   -L"$ROOT/install/lib64" -Wl,-rpath,"$ROOT/install/lib64" -lprojectM-4 $(pkg-config --cflags --libs sdl2) -lGL -lm
echo "built $ROOT/pmrender"
