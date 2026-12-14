# App Efficiency — Review Findings & Fix Plan

Branch: `perf/app-efficiency` (from `fix/settings-dialog-leak`, 8c7ad34)
Scope: what's left after the mini visualizer CPU pass
(`docs/mini-viz-cpu-efficiency.md`): main window, audio path, colour
sampling, the two 3D kinds, the FFT, and the memory footprint.
Same rule as last time: measure, fix, re-measure.

## Baseline (measured 2026-12-13, 8c7ad34, headless, isolated config)

### CPU — `perf.py`

| Case | Cost | ~% of a core in real use |
|---|---|---|
| Waterfall, new row (Textured on = default) | 11.9 ms | ~15% (row every 0.08 s) |
| Waterfall, auto-rotate | 13.0 ms/frame | ~30%+ |
| Terrain, new row | 7.3 ms | ~9% |
| Shared FFT (`spectrum_magnitudes`, pure Python) | 3.1 ms/chunk | ~7% while any spectral window is open |
| Spectrum default / 64 bars | 3.1 / 5.2 ms/frame | ~7 / 12% |
| Oscilloscope / X-Y / Vector Scope | 2.3–2.9 ms/frame | ~6–7% each |
| Spectrogram new column | 1.7 ms | ~1–2% |
| VU / Peak / DVD / Pipes | < 0.3 ms | ~1% |

Waterfall profile (60 frames): 33,810 `stroke()` = 0.335 s → **~5.6 ms
of the 11.9 ms is the per-quad antialiased outline**. Terrain profile:
73,920 `project_3d_point` calls + the Python loop around them ≈ 3.3 ms
of 7.3 ms.

### Memory — `/proc/self/status` + tracemalloc

| Point | VmRSS | RssAnon |
|---|---|---|
| Python + imports | 87 MB | 45 MB |
| Main window, projectM running | 226 MB | 120 MB |
| + 6 mini visualizers | 262 MB | 157 MB |

Python heap is only ~19 MB of that. The preset catalog is ~8–10 MB of
it: zipfile `ZipInfo` per member (~5 MB), 9,984 eagerly built
`PresetTreeNode`s (~2.4 MB), retained pathlib objects (~2.8 MB). The
rest of RSS is native (GTK, GL driver, projectM). Headless runs use
software GL, so absolute numbers differ on real hardware, but the
deltas hold.

## Fixes (priority order)

### Phase 1 — small, low-risk, everyone benefits

**1. pactl event filter matches sink-inputs** — `window.py:7049`
`"on sink" in line` also matches `Event 'change' on sink-input #N`,
so every volume change, track change or stream start/stop in *any*
app runs `on_pactl_event` → `rebuild_audio_source_menu` →
`list_sink_labels` (+ `list_sinks` when pinned): 2–3 blocking
`subprocess.check_output(["pactl", ...])` calls on the main thread.
- Match only `" on sink #"` and `" on server"`.
- Move the `pactl` queries into the existing watcher thread; hand the
  parsed result to the main thread with one `GLib.idle_add`, which
  only swaps the combo row's model.
- Verify: `pactl subscribe` alongside a volume drag in another app,
  confirm no rebuilds; unplug/replug or switch a sink, confirm the
  Audio Source row still updates and the pinned-sink fallback works.

**2. Main visualizer uncapped by default** — `window.py:3210`
The Framerate slider's initial value is 61 (= Uncapped), so on a
120/144/165 Hz monitor projectM renders 2–2.75× the frames of 60.
- Default 61 → 60. Saved values are respected (your own
  `settings.json` doesn't store it, so you'd get the new default).
- Check `tests/test_settings_integrity.py` and Reset All Preferences.

**3. Colour sampling runs when nothing uses it** — `window.py:338`,
`window.py:2840`
`projectm_view.on_colors` is always set: every 0.15 s a GPU downscale
+ synchronous `glReadPixels` (a pipeline stall) + an idle callback.
`update_main_visualizer_palette` (~1.5 ms on the real 32×32 sample)
then runs whenever *any* aux window is open.
- Add `AuxVisualizerWindow.uses_main_colors()`: any `*_palette` /
  `color_mode` == `"main"`, `color_sync > 0`, `background_mode ==
  "main"`, `peak_hold_tint == "main"`.
- Add `MelangeWindow.update_color_sampling()`: sets/clears
  `projectm_view.on_colors` from (any aux uses main colours) or (Now
  Playing text/bg follows main). Call it on aux open/close, on those
  settings changing, and on Now Playing source changes.
- Verify: `colors.py`, `np_follows.py`, `bg.py`; Match still tracks
  the main viz when turned on mid-session.

**4. Free the pause snapshot on unpause** — `projectm_view.py:615`
`frozen` (a full-res RGBA texture + FBO, ~33 MB VRAM at 4K) lives
until unrealize. Free it on the next `on_render` after unpausing (the
GL context is current there; `set_paused` can't assume it is).

### Phase 2 — the 3D kinds

**5. Waterfall outlines** — `aux_window.py:5044`
- Try A: outline stroke with `ANTIALIAS_NONE`. Measure.
- Try B (if A isn't enough or looks bad): when
  `waterfall_height_scale == 0` the surface is flat, so occlusion
  can't happen. Draw all fills, then every grid line as one path and
  one `stroke()`.
- Keep the interleaved per-quad order when height > 0 (the
  stray-wireframe bug it fixed is real).
- Target: 11.9 → ~6–7 ms per row.

**6. Reuse the 3D ImageSurfaces** — `aux_window.py:4669`, `:4910`
Both kinds allocate a new window-sized ARGB32 surface every render
(~12/s; 0.75 MB at 520×360, 4× that on HiDPI). Keep it while the size
is unchanged; clear with `OPERATOR_CLEAR` and repaint.

**7. Terrain projection** — `aux_window.py:4664`
The projection is linear (no perspective divide), so per render:
precompute per-bin `(x·cos_a, x·sin_a)` and per-row `(y·sin_a,
y·cos_a)` once, then each point is two multiply-adds inline instead of
a method call. The baseline (z = 0) is the same per-bin terms with no
z, so derive it instead of projecting it again. Apply the same inline
form to the Waterfall grid. Target: Terrain 7.3 → ~4.5 ms.

- Verify phase 2: `drawfuzz.py` (51 cases) plus before/after
  screenshots of Terrain/Waterfall at default, flat, tall and rotated
  settings.

### Phase 3 — FFT out of Python

**8. FFT in C via libgstfft** (changed from the original plan)

The first idea was GStreamer's `spectrum` element in the capture
pipeline. Calibration (1 kHz sine, both paths) showed why not: its
magnitudes arrive as a `GstValueList`, which PyGObject can't convert
without the gst-python overrides (not in the runtime). Parsing the
message string costs ~0.7 ms. It also uses a Hamming window and
averages over its interval, so the bars would look different.

Instead, `spectrum_magnitudes` calls GStreamer's C FFT
(`libgstfft-1.0.so.0`, `gst_fft_f32_fft`) through ctypes, as
projectm_view.py already does for libprojectM. It's the same transform
and scale as `real_fft_magnitudes` (max relative difference 1.7e-5,
float32), 0.31 ms vs 1.25 ms per call in the runtime. The Python FFT
stays as the fallback if the library can't be loaded. This also speeds
up the per-window FFT of gain != 1.0 windows.

### Phase 4 — memory and polish

**9. Lazy preset tree** — `window.py:5504`, `:151`
Build leaf `PresetTreeNode`s in `create_children` when a folder is
expanded, not for all 9,984 at startup. Folders keep a reference to
their name list. ~2 MB.

**10. ~~Drop retained pathlib objects~~** (dropped: the ~2.8 MB
"pathlib" allocations are the preset *name strings* - `Path.stem`
results kept as catalog keys - not Path objects. Needed data.)

**11. Compact zip index (optional)** — `projectm_view.py:272`
`zipfile.ZipFile` keeps a `ZipInfo` per member (~5 MB). Replace it with
`{member: (header_offset, compress_type, compress_size)}` + raw read
and zlib inflate. Only if 9–10 leave memory still worth chasing; it
replaces stdlib code with our own.

**12. Mirror Reflection renders twice** — `aux_window.py:2502`
Render once into `push_group()`, paint that pattern for the main area,
then paint it flipped and masked for the reflection. Halves Spectrum
and Spectrogram cost with reflection on.

**13. Silence gate (decision needed)**
While audio is digital silence (player paused, stream still open)
every mini viz redraws at full rate. Cheap detection in
`forward_audio_to_aux_windows` (`max`/`min` of the `array('h')`, in C).
After ~3 s of silence, stop queueing draws until sound returns.
Behaviour change: Spectrogram/Waterfall/Terrain freeze instead of
scrolling empty rows. Relates to the TODO "Silence auto-pause" entry.
**Skip unless you want that behaviour.**

### Harness fixes (do first, so the numbers are right)

- `perf.py` `REF main_palette_update` uses a 160×90 fixture (14× the
  real 32×32 sample) and reports 22 ms. Make it 32×32 (real ≈ 1.5 ms).
- Add `perf.py` rows: Waterfall textured vs not, flat vs tall.
- Add a startup memory probe (RSS + tracemalloc top 15 + PresetTreeNode
  count) as `tools/headless-tests/mem.py`.
- Optional: give `pactl subscribe` `PR_SET_PDEATHSIG` (via
  `preexec_fn`) so it dies with Melange. Killed headless runs leave it
  behind today; three of them from 2026-12-01 are still running.

## Verification loop (per phase)

1. `perf.py` before/after (same machine, same session — REF rows to
   sanity-check machine speed).
2. `drawfuzz.py` 51/51, `leaks.py`, `python -m pytest tests/`.
3. Phase-specific checks listed above.
4. Phase 4: `mem.py` before/after.
5. Update TODO.md and the Results section below.

## Expected outcome

| Situation | Before | Target |
|---|---|---|
| Main viz on a 144 Hz monitor | 144 fps | 60 fps (~58% less GPU) |
| Any mini viz open, no Match | sampling + palette maths 6.7×/s | 0 |
| Waterfall (default), per row | 11.9 ms | ~6 ms |
| Terrain, per row | 7.3 ms | ~4.5 ms |
| Shared FFT | 3.1 ms/chunk | ~0 (Python side) |
| Volume change in another app | 2–3 blocking `pactl` calls | 0 |
| Startup Python heap | ~19 MB | ~13–15 MB |

## Status

- [x] Review + baseline (this doc)
- [x] Harness fixes (perf.py fixture + variants + warmed FFT REF, mem.py, efficiency.py)
- [x] Phase 1 (fixes 1–4)
- [x] Phase 2 (fixes 5–7)
- [x] Phase 3 (fix 8, via libgstfft instead of the spectrum element)
- [x] Phase 4: fix 9 and fix 12. Fix 10 dropped (not waste). Fix 11 skipped
  (~3–4 MB, not worth replacing stdlib zip reading). Fix 13 not done (needs a
  decision on the behaviour change).

## Results (2026-12-13)

### CPU — A/B in one session

Old (8c7ad34) vs new Python package, loaded over the same installed
Flatpak via PYTHONPATH. Two rounds in order old, new, new, old.
Unchanged code (scopes, VU, palette math) stays within ±3% between
runs, so these differences are real. The baseline table above came from
a separate run on a slower machine state; use these numbers.

| Case | Old (r1 / r2) | New (r1 / r2) | Change |
|---|---|---|---|
| FFT 2048 (warm) | 1.49 / 1.28 ms | 0.26 / 0.26 ms | **−81%** |
| Waterfall, new row | 11.42 / 11.47 | 4.66 / 4.80 | **−59%** |
| Waterfall, auto-rotate | 11.79 / 12.39 | 5.26 / 5.33 | −56% |
| Waterfall, Match active | 13.02 / 11.68 | 5.35 / 5.34 | −57% |
| Terrain, new row | 7.20 / 6.98 | 4.02 / 4.07 | **−43%** |
| Terrain, Match active | 8.06 / 7.07 | 4.60 / 4.59 | −39% |
| Spectrum (bench computes its own FFT) | 2.98 / 2.97 | 1.80 / 1.80 | **−39%** |
| Spectrum, 64 bars | 5.36 / 5.03 | 3.85 / 3.84 | −26% |
| Spectrogram, new column | 1.63 / 1.63 | 0.44 / 0.44 | **−73%** |
| Oscilloscope / X-Y / Vector Scope | unchanged | unchanged | ±3% |

Correction to the review: the "3.1 ms shared FFT" was a single cold call
(table setup included). Warm, it was ~1.4 ms, about 3% of a core at
~24 chunks/s, not 7%. It's now ~0.6%.

Not visible in perf.py (they're outside the draw path), verified by
`efficiency.py` instead:
- No color readback or palette math while nothing uses the main
  visualizer's colors (was every 0.15 s with any mini viz open).
- Main view capped at 60 fps by default.
- No pactl calls on the main thread for other apps' stream events.
- Pause snapshot texture freed on unpause.

### Memory — mem.py

| | Before | After |
|---|---|---|
| Main window, VmRSS / RssAnon | 230 / 122 MB | 219 / 113 MB |
| + 6 mini visualizers | 265 / 157 MB | 251 / 144 MB |
| PresetTreeNode objects at startup | 9,984 | 10 |
| Python objects | 80,276 | 50,731 |
| tracemalloc total | 18.9 MB | 15.9 MB |

### Rendering

Old-vs-new pixel comparison on identical data: Terrain (default,
rotated) and untextured Waterfall are pixel-identical. Mirror Reflection
(bars, LED, smooth, spectrogram) is pixel-identical. Textured Waterfall
differs only in the outlines (crisp instead of antialiased). drawfuzz
51/51, leaks 9/9, np_follows 12/12, efficiency 21/21. colors.py and
bg.py are stale (see TODO.md).
