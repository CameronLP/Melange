#!/usr/bin/env bash
# Render presets with libprojectM 4 (tools/presets/pmrender) and save PNG frames.
#
#   tools/presets/render.sh [-t "4 10 20"] preset.milk [...]
#
# Output: /tmp/milkdrop-render/<name>_<t>.png, <name>.log, and <name>.png
# (the frames side by side). Prints one line per preset: OK or FAIL plus
# the warnings/errors projectM logged.
set -u
TIMES="4 10 20"
if [ "${1:-}" = "-t" ]; then TIMES=$2; shift 2; fi
BIN=$HOME/.cache/milkdrop-test/pmrender
[ -x "$BIN" ] || "$(dirname "$0")/build_pmrender.sh"
OUT=${RENDER_OUT:-/tmp/milkdrop-render}
mkdir -p "$OUT"
for f in "$@"; do
  name=$(basename "$f" .milk)
  rm -f "$OUT/${name}"_*.ppm "$OUT/${name}"_*.png
  timeout 300 "$BIN" "$f" "$OUT/$name" 640 360 30 $TIMES > "$OUT/$name.log" 2>&1
  rc=$?
  ins=()
  for t in $TIMES; do
    if [ -f "$OUT/${name}_$t.ppm" ]; then
      ffmpeg -hide_banner -loglevel error -y -i "$OUT/${name}_$t.ppm" "$OUT/${name}_$t.png" && rm "$OUT/${name}_$t.ppm"
      ins+=(-i "$OUT/${name}_$t.png")
    fi
  done
  n=$(( ${#ins[@]} / 2 ))
  if [ "$n" -gt 1 ]; then ffmpeg -hide_banner -loglevel error -y "${ins[@]}" -filter_complex "hstack=inputs=$n" "$OUT/$name.png"
  elif [ "$n" -eq 1 ]; then cp "${ins[1]}" "$OUT/$name.png"; fi
  # level 4 = warning, 5+ = error; "Using fallback shader" means a shader failed to compile
  msgs=$(grep -E "LOAD FAILED|LOG\[[4-9]\]" "$OUT/$name.log" | sort -u | head -3 | cut -c1-200 | tr '\n' ' ')
  if [ $rc -eq 0 ] && ! grep -qE "LOAD FAILED|fallback shader|Could not compile" "$OUT/$name.log"; then echo "OK   $name $msgs"; else echo "FAIL $name (rc=$rc) $msgs"; fi
done
