# Mini Visualizer CPU Efficiency — Baseline & Fix Plan

Branch: `perf/miniviz-cpu` (from `fix/migration-cleanup`)
Scope: make the mini visualizers (aux windows) cheaper on CPU, driven by
measurement, not guesses. Answers the TODO.md "Mini Visualizer efficiency"
entry ("make the miniviz graphics more efficient, they cause lag") and the
"share FFT" / spectrogram-lag reports under it.

## Method

`tools/headless-tests/perf.py` (committed on the branch) drives every kind
inside the installed Flatpak under headless mutter with isolated config
(see `tools/headless-tests/README.md`) and measures, per kind and per
suspect setting:

- `push` — `push_audio()` per 1024-frame chunk (runs ~24/s per open window,
  even when drawing is frame-capped)
- `cheap` / `expens` — draw cost with / without a new spectrogram/terrain row
- `match-idle` / `match-active` — Match mode (`color_sync=1`, "main"
  palettes) with the main palette updating at the real 2 Hz cadence
- `tick` — `dvd_tick`/`pipes_tick` + draw (their own timers)
- cProfile top functions for the heaviest kinds

Percentages below = ms/frame × 30 fps cap = % of one core.

## Baseline (measured 2026-11-30, commit 8276b95)

### When CPU is high

| Situation | ms/frame | ~% of a core |
|---|---|---|
| Oscilloscope, Rainbow + 2048-pt Time Base | 15.6–19.8 | **~50–59%** |
| Match + Color Sampling Rate 0.05 s: Waterfall (playing) | ~12.6 | **~38%** |
| Spectrum, 64 bars | ~8 | ~24% |
| Match + 0.05 s: Terrain (playing) | ~8.2 | **~24%** |
| X-Y / Vector Scope, rainbow | 5.3–7.1 | 16–21% |
| Waterfall auto-rotate | 12.3 | ~37% |
| Terrain auto-rotate | 7.3 | ~22% |
| Spectrum default | 3.7–4.3 | ~12% |
| Match + 0.05 s: Spectrum | ~5.7 | ~17% |
| Oscilloscope / X-Y / Vector Scope default | 2.2–2.9 | 7–9% |
| Waterfall / Terrain steady state (new row every ~2.4 frames) | 4.5 / 2.8 avg | 13 / 8% |
| **Shared FFT in `window.py`: 3.2–3.6 ms × ~24 chunks/s, computed whenever ANY aux window is open — even a lone VU meter that never uses it** | | **~9% always-on** |
| Spectrogram (fixed earlier) | ~0.6 avg | ~2% |
| VU / Peak / DVD / Pipes | 0.04–0.3 | ~1% |

Stacking multiplies: rainbow scope + rotating waterfall + 64-bar spectrum ≈
1.2 cores of Python/Cairo.

### Match mode specifics

- `update_main_visualizer_palette` itself: 0.93 ms/call at the real 32×32
  sample → ~2% of a core even at the 0.05 s minimum. Sampling is not the
  problem.
- Every sample bumps `MAIN_PALETTE_VERSION`; on live content the eased
  palette genuinely moves almost every sample (18/20 in a test of a
  slowly-changing scene) → **a "skip if unchanged" gate cannot save the
  live case** (only paused/static scenes).
- Each bump invalidates every matched window: LUTs, terrain/waterfall
  surface caches, spectrogram image → matched 3D kinds re-render full
  surfaces up to 20×/s at 0.05 s polling, even in silence.
- Worst permitted state: waterfall + terrain + spectrum all matched at
  0.05 s ≈ **~0.8 of a core**.
- Color Sampling Rate setting exists: `window.py:5054`, range 0.05–1.0 s,
  default 0.15.

### Profile attributions

- Waterfall: 563 `stroke()` + `fill_preserve()` per frame — one Cairo
  stroke per *cell* (`render_waterfall_surface`).
- Rainbow line kinds: one stroke per *point* (2048/frame on oscilloscope).
- Spectrum LED: ~674 `color_mode` property + `meter_color` calls per frame
  (one per LED segment).
- Pure-Python radix-2 FFT: ~0.9 ms per 2048-point transform.

## Fixes (priority order)

1. **Merge same-color runs in per-point/per-cell coloring** — quantize to a
   ~32-step LUT, stroke runs instead of single points/cells.
   Oscilloscope rainbow 2048pt: ~16–20 → ~3 ms expected; same technique
   for X-Y, Vector Scope, waterfall rows.
   *Tradeoff to verify visually:* slightly coarser gradient banding.
2. **Throttle matched 3D re-renders to the row cadence** (~12.5/s) — a
   color-only dirty flag waits for the next row instead of re-rendering
   immediately. Makes 0.05 s polling cost the same as 0.15 s: waterfall
   ~38 → ~13%, terrain ~24 → ~8%. Polling-rate-proof by construction.
3. **Gate the shared FFT** in `forward_audio_to_aux_windows` on at least
   one open spectral window (spectrum/spectrogram/terrain/waterfall/pipes)
   existing — kills the ~9% always-on tax for meter/scope-only setups.
4. **Spectrum LED: per-bar color once per frame** instead of per-segment
   property lookups (~3.7 → ~2 ms expected). Cache keyed on the existing
   `color_signature` machinery so palette bumps still propagate.
5. **No-op palette bump gate** (delta < 1/255 → no `MAIN_PALETTE_VERSION`
   bump) — free win for paused main viz / static presets; measured to be
   *insufficient* for live content (see above), so paired with fix 2.
6. **push_audio micro-opts** — skip the per-window mono mix + list slice
   when shared magnitudes are in use and gain is neutral; reuse the
   forwarder's mono. Small (~0.1 ms × windows × 24/s) but free.

## Verification loop (per fix)

1. Re-run `perf.py` (needs a `poll=0.05` match variant for fix 2/5) —
   before/after ms/frame.
2. `auxfuzz.py` + spot-check `osc.py`/`colors.py`/`rev2.py` for rendering
   regressions (runmerging especially — verify visually identical output
   at default settings, acceptable banding only in rainbow modes).
3. Update the TODO.md "Mini Visualizer efficiency" entry with findings.

## Status

- [x] Branch `perf/miniviz-cpu` created from `fix/migration-cleanup`
- [x] Harness committed (`perf.py`, commits 1f6d89b, 8021671)
- [x] Baseline measured (numbers above)
- [ ] Fixes 1–6
- [ ] Verification + TODO.md update
