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
- [x] Fixes 1–6 (commit 964abeb, plus key-arithmetic inlining c06b4bc)
- [x] Verification + TODO.md update

## Results (measured 2026-12-01, after commits 964abeb + c06b4bc)

Post-fix numbers come from a machine running ~10-15% slower than
baseline day (REF numbers confirm), so real gains are slightly better
than the raw deltas.

| Case | Before | After |
|---|---|---|
| Oscilloscope, Rainbow + 2048-pt Time Base | 15.6–19.8 ms (~59% core) | **6.4 ms (~19%)** |
| X-Y Scope, rainbow | 6.6 ms | **3.6 ms** |
| Vector Scope, rainbow | 5.3 ms | **3.5–4.6 ms** (run-to-run noise; profile structure identical) |
| Spectrum, rainbow | 5.3 ms | **3.9 ms** |
| Spectrum, LED | 3.8 ms | **3.2 ms** |
| Spectrum, 64 bars | 8.0 ms | **5.6 ms** |
| Spectrum, default | 3.7 ms | **3.4 ms** |
| `push_audio` per chunk per window | 0.03–0.10 ms | **0.002–0.009 ms** (mono shared, deque buffer) |
| Match idle palette-bump frame, Terrain | 1.9 ms (forced re-render) | **0.7–0.9 ms** (colors-stale, throttled) |
| Match idle palette-bump frame, Waterfall | 2.4 ms | **1.0 ms** |
| Shared FFT while only meters/scopes open | ~9% of a core, always | **0** (gated on a spectral window with neutral gain) |
| `update_main_visualizer_palette` on a static main viz | bumps version every call | **no-op** (< 1/255 gate) |

Render correctness: `tools/headless-tests/drawfuzz.py` — 51/51 cases
pass (every kind at extreme settings incl. all new code paths:
run-merged rainbow smooth/straight/vertical/2048-pt, LED lengthwise
rainbow at 64 bars, matched+reversed+main across all 11 kinds,
degenerate 2x2 and 120x80 sizes).

### Verification notes

- `auxfuzz.py` could not be used: it is **stale against the current
  settings UI** (drives `settings_split` / `settings_button.set_active`,
  removed by the settings-dialog migration, commit 723c0c4) and dies
  silently on its first kind (its excepthook appends but never prints
  before the callback chain is killed). Broken before this branch;
  needs a rewrite for the dialog UI (logged in TODO.md).
- `perf.py` gained `match-fastpoll(0.05s)` rows and now feeds windows
  the way `window.py` does (shared mono, `push_audio(l, r, None, mono)`).
- Flatpak runs of the headless tests can leave a stray instance holding
  the output pipe open - the command looks hung after the test already
  finished. `flatpak ps` / `flatpak kill com.cameronlp.Melange` clears it.

## Follow-up (2026-12-13)

Further mini visualizer work is in `docs/app-efficiency-plan.md`
(branch `perf/app-efficiency`): the shared FFT now runs in C through
libgstfft (1.4 → 0.26 ms per chunk), Mirror Reflection renders its content
once, and Waterfall, Terrain and Spectrogram are 43–73% cheaper per new
row. Same-session A/B numbers are there; the table above is superseded for
those kinds.
