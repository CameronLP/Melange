# Mini Visualizers on the GPU — Rewrite Plan

Branch: `perf/mini-viz-gl` (from main, 5396325)
Decided 2026-12-19. Replaces step 2 of the mini visualizer refactor in
TODO.md ("restructure, not rewrite") for the drawing; the window shell
and the saved settings stay.

## Why

Sampling the running app (2026-12-19, Iris Xe, several mini
visualizers open) put the GTK main thread at ~84% of a core. libprojectM
was in **0 of 80** stack samples and Mesa's GL driver in 3; **Cairo was
in 49**, called from the mini visualizers' draw functions, most of the
rest was the Python around them. projectM is cheap because it draws on
the GPU. The mini visualizers rasterize every bar, line and fill on the
CPU with Cairo, every frame, and ~3,000 lines of `aux_window.py` do it.

## Decisions

| Question | Decision |
|---|---|
| Saved settings | Stay compatible: existing `mini_visualizers.json` loads, every setting keeps its name. Old values that no longer mean anything get a mapping. |
| Pipes | **Removed.** Most code of any kind (its own simulation and 3D tubes) for the least use. |
| Oscilloscope / X-Y | Stay separate kinds. |
| Terrain / Waterfall | **Merged into Waterfall** (it looks best). Terrain's saved settings migrate to Waterfall; opening "terrain" opens Waterfall. |
| Silence gate | Yes: after ~3 s of digital silence stop drawing and keep the last frame; resume on sound. A "Keep drawing during silence" switch, off by default. |
| Window shell | `MiniVisualizerWindow` stays (chrome, settings, saving, colours, the edge-case fixes). Only what draws inside it is replaced. |
| Cairo fallback | None in the end state: software GL (llvmpipe) runs the same shaders, and a few draw calls cost about what Cairo costs today. During the transition the old Cairo path is the fallback when GL fails to start. |

## Design

```
Audio (shared)      GStreamer capture → FFT (libgstfft) → per frame:
                      bar levels / holds, spectrogram history, waveform, levels
Kind                update(audio) → small arrays (no drawing)
                    draw(gfx)     → uniforms + 1–3 draw calls
MiniGLCanvas        Gtk.GLArea under the existing DrawingArea; driven by queue_frame
gfx.py              GL through ctypes (as projectm_view.py does): shaders,
                    textures, a full-window quad
```

Most kinds are one fragment shader over a full-window quad, reading
small textures: the shader works out each pixel's colour from the bar
levels, the history ring, or the waveform. Palettes are 256×1 lookup
textures built from the existing `palette_color` LUTs, so Match, Reverse
and palette changes cost one 1 KB upload.

| Kind | GPU form |
|---|---|
| Spectrum (bars, LED, smooth) | Fragment shader over a (levels, holds) texture. The smooth curve is the same Catmull-Rom spline, evaluated per pixel. |
| Spectrogram | Ring texture of quantized levels, one column written per new FFT row; the shader scrolls by offset. |
| Waterfall | Grid mesh, heights from the same kind of ring texture, projected in the vertex shader; depth buffer instead of per-quad paint order. |
| Oscilloscope, X-Y, Vector Scope | Waveform texture; thick antialiased lines. Vector Scope trails in a faded framebuffer. |
| VU, Peak | Fragment shader over a few level uniforms. |
| DVD | Textured quad; logo drawn once into a texture. |

Text (frequency labels, scales) stays Cairo, in the DrawingArea above the
GL canvas. It's redrawn only when a setting, the theme or the size
changes, not per frame.

Mirror Reflection is the kind drawn a second time with a flipped
viewport and a fade, not an offscreen group.

### Per-frame rules

- No per-sample or per-pixel Python loops in the frame path.
- Only the GL canvas redraws per frame; the DrawingArea (labels, input)
  redraws on changes only.
- The frame rate cap and the silence gate decide whether a frame is
  queued at all. GTK stops a hidden/minimized window's frame clock.

## Phases

1. **Spike (this branch).** `gfx.py`, `MiniGLCanvas`, Spectrum (all three
   styles, peak hold, mirror) and Spectrogram as shaders, behind a hidden
   `mini_renderer` setting (`"cairo"` default, `"gl"` opt-in;
   `MELANGE_MINI_RENDERER=gl` overrides). Measure CPU against Cairo on
   real hardware. **Stop and rethink if it isn't at least 5× cheaper.**
2. Waterfall (with the Terrain merge and migration), then Oscilloscope,
   X-Y, Vector Scope, VU, Peak, DVD. One PR each, checked against
   reference screenshots of the Cairo version.
3. Remove Pipes. Silence gate.
4. GL by default; delete the Cairo drawing code.
5. Declarative settings (old TODO step 3) on its own schedule.

## Risks

- GTK may hand out a GLES context: shaders are written to compile as
  both `#version 330 core` and `#version 300 es`.
- HiDPI: line widths and margins follow the widget's scale factor.
- Antialiasing won't match Cairo pixel for pixel; screenshot comparisons
  need a tolerance.
- One GL context per window: fine for a handful of windows.

## Status

- [x] Plan (this doc)
- [x] Phase 1 spike: Spectrum + Spectrogram on GL, measured (below)
- [x] Cut the fixed per-frame floor (see Spike results) before phase 2
- [x] Phase 2: Waterfall on GL, Terrain merged into it (below)
- [x] Phase 2: Oscilloscope on GL (below)
- [x] Phase 2: X-Y Scope on GL (below)
- [x] Phase 2: Vector Scope on GL (below)
- [x] Pipes removed
- [x] Silence gate: mini visualizers hold their last frame after 3 s of digital silence (peak ≤ 4/32767); Preferences › Mini Visualizers › Keep Drawing During Silence turns it off
- [x] GL is the default for Spectrum, Spectrogram, Waterfall, Oscilloscope, X-Y and Vector Scope (`MELANGE_MINI_RENDERER=cairo` or `"mini_renderer": "cairo"` in settings.json goes back to Cairo; a window whose GL context fails falls back by itself)
- [x] VU, Peak and DVD stay on Cairo: VU and Peak cost 2.1–2.3% of a core with Cairo, below a GL window's ~3% floor (GTK's frame work plus a context per window); DVD is 5.2% (4.7% after it stopped redrawing per audio chunk; a GL port would save at most ~1.7% more, so it stays on Cairo). So "delete the Cairo drawing code" (phase 4) is dropped: the Cairo layer stays for text labels anyway

## Spike results (2026-12-19)

`tools/headless-tests/glspike.py`, headless mutter on the real GPU
(Mesa Iris Xe), main visualizer off, one 520×360 window, CPU above a
no-window baseline, rounds ordered cairo/gl/gl/cairo and averaged:

| Case | Cairo | GL | Picture diff (mean, 0–255) |
|---|---|---|---|
| Spectrum LED (default) | 14.0% | 7.3% | 1.8 |
| LED, gradient + peak hold, 48 bars | 19.3% | 7.0% | 1.3 |
| LED, classic, outline hold | 12.8% | 6.7% | 1.9 |
| Smooth, gradient, mirror, hold | 10.6% | 6.3% | 1.4 |
| Spectrogram | 5.2% | 6.6% | 2.9 |
| Spectrogram, vertical, mirror | 5.6% | 5.1% | 1.8 |

The pictures match. The drawing itself got ~5× cheaper (cProfile, 6 s:
`render_spectrum_led` 5.6% of a core vs `on_render` 1.2%), but GL lands
on a **~6–7% floor whatever it draws**, so the window as a whole is
only ~2× cheaper for Spectrum and no cheaper for Spectrogram (already a
cached image). The floor, from the same profile:

- **Audio path, ~3.7%:** `forward_audio_to_aux_windows` builds left,
  right and mono as Python lists per 1024-sample chunk, and runs the FFT
  per chunk (~43/s) though frames only need it ~21/s.
- **GTK's frame, ~3.6%:** main-loop iteration time outside Python
  (layout, snapshot, handing the GL texture to the renderer).

The audio path is shared by all open windows, so it's paid once however
many are open; per extra window GL costs ~1–4% vs Cairo's 5–19%. Next:
FFT only when a frame needs it, and the int16→float/mono conversion out
of Python (a mono branch in the GStreamer capture pipeline), then
re-measure.

Found on the way: in GTK 4.20 a GLArea needs `queue_render()` (plain
`queue_draw()` doesn't re-render), and queueing it from inside another
widget's draw function stalls the window's frame clock to ~1 frame/s,
so the labels layer defers it to an idle callback.

## Audio path cut (2026-12-19)

- `forward_audio_to_aux_windows` builds left/right float lists only when
  an open window reads them (not for Spectrum, Spectrogram, Terrain,
  Waterfall at neutral gain), and the mono mix in one pass straight from
  the int16 samples.
- The shared FFT is a `SharedSpectrum`, computed the first time a frame
  asks for it after a new chunk: ~21/s instead of ~43/s, and never for a
  hidden window.
- `spectrum_magnitudes` copies with one memmove and windows in C
  (`gst_fft_f32_window`, periodic Hann: magnitudes within 0.04% of the
  peak of the old ones, bar heights within 0.00015).

Same measurement as above:

| Case | Cairo | GL |
|---|---|---|
| Spectrum LED (default) | 7.1% | 3.4% |
| LED, gradient + peak hold, 48 bars | 11.1% | 3.4% |
| LED, classic, outline hold | 7.3% | 3.4% |
| Smooth, gradient, mirror, hold | 6.5% | 3.6% |
| Spectrogram | 2.7% | 2.8% |
| Spectrogram, vertical, mirror | 3.4% | 3.1% |

Both renderers got cheaper (the audio path is shared). Profile of the GL
Spectrum window now: audio forwarding 0.8% (was 3.7%), FFT 0.55%, the
whole GL frame including the FFT 1.45%; the rest is GTK's frame work.

Regression runs (headless): drawfuzz 51/51, vstest 3/3, colors 19/19,
rev2 126/126. `peak.py` and `osc.py` fail identically on main (stale
row names, `KeyError: 'Scale'` / `'Line Width'`), not from this change.

## Waterfall on GL, Terrain merged (2026-12-19)

- `WaterfallRenderer` in `src/mini_gl.py`: the (rows − 1) × (bins − 1)
  grid of quads is generated from `gl_VertexID`, with no vertex buffers.
  Heights come from a rows × bins R32F texture that is re-uploaded only
  when a row arrives. The vertex shader projects with the same oblique
  camera as `project_3d_point`, and a depth buffer replaces the
  per-quad back-to-front sort. Each cell has one flat colour from the
  palette LUT. Textured draws the 1 px dark cell outline in the
  fragment shader. Waterfall has no Mirror Reflection, so it draws its
  own geometry instead of the full-window pass.
- The axes are still drawn by Cairo in the layer above. While the view
  turns (auto-rotate), the GL side asks for that layer to be redrawn
  outside its own render.
- Terrain is gone as a kind: its menu entry, action, settings page and
  drawing code are removed. `saved_kind_settings("waterfall")` falls
  back to the saved `terrain` section, with `terrain_*` renamed to
  `waterfall_*`, until Waterfall has saved settings of its own. The old
  section is dropped the first time Waterfall saves.

Measured as before (one 520×360 window, Iris Xe, main visualizer off):

| Case | Cairo | GL |
|---|---|---|
| Waterfall, defaults | 8.7% | 3.8% |
| Flat, axes, Fire | 9.0% | 4.1% |
| Tall (1.5), auto-rotate, axes | 9.1% | 5.6% |

In the auto-rotate case, the extra cost on GL is the axes layer, which
is redrawn on every frame while the view turns. Screenshots match the
Cairo version: the differences are the moment the audio was sampled
and the angle under auto-rotate.

## Oscilloscope on GL (2026-12-19)

- `OscilloscopeRenderer`: one full-window pass draws the two panels
  (the faint fill and the centre line). Then each trace is one quad
  per pair of neighbouring samples, built in the vertex shader from a
  2048 × 2 R32F samples texture. The fragment shader antialiases by
  distance to the segment, which also rounds the joins. Colours use
  the palette LUT at Cairo's 64 run steps, either along the trace or
  by amplitude. The trigger search and Time Base slicing are unchanged
  (Python, same functions).
- The L/R labels are drawn by the Cairo layer above.
- Cairo drew the R panel's centre line at the L trace's width
  (leftover line-width state); GL draws both at 2 px.

| Case | Cairo | GL |
|---|---|---|
| Defaults (solid) | 10.8% | 3.0% |
| Plasma along the trace, 2.5 px | 9.1% | 3.0% |
| Fire by amplitude, 5 px, 2048 samples, no trigger | 33.3% | 3.1% |

Drawn from identical frozen samples, the Cairo and GL pictures match.

## X-Y Scope on GL (2026-12-19)

- `XYRenderer`: the crosshair (when labels are on) is drawn in one
  full-window pass. The trace is straight segments, or Catmull-Rom
  curves tessellated into 6 pieces per segment in the vertex shader,
  drawn with the Oscilloscope's antialiased segment shader.
- Cairo stroked the solid trace as one path at 85%, so where it
  crossed itself it didn't get brighter. GL matches that: the trace is
  drawn into an offscreen buffer (`_Target`, which Vector Scope's
  trails will reuse) with MAX blending, then laid over at 85%.
- The Points subsampling (evenly spaced, ending on the last sample),
  Goniometer, Maintain Aspect Ratio and X/Y scale all work as before.
  The labels stay in the Cairo layer.

| Case (test loop is mono, so a diagonal line) | Cairo | GL |
|---|---|---|
| Defaults (curved, solid) | 7.2% | 3.0% |
| Straight, Candy gradient, 3 px | 5.4% | 3.1% |
| Goniometer, 256 points, no letterbox | 3.6% | 3.2% |

With real stereo content Cairo costs more, because more of the trace
is on screen. Drawn from identical frozen stereo samples (Lissajous
figures plus noise), the Cairo and GL pictures match for curved/solid,
straight/gradient and goniometer/gradient.

## Vector Scope on GL (2026-12-19)

- `VectorScopeRenderer`: the phosphor trail is a persistent offscreen
  `_Target`. Each frame it fades like the Cairo version: background
  colour at (1 − Persistence) laid over, or with a transparent
  background everything already there is multiplied by Persistence
  (Cairo's DEST_OUT).
- The frame's dots are antialiased squares built from a samples
  texture in the vertex shader. They are drawn into a second target
  with MAX blending (Cairo filled them as one path) and laid onto the
  trail at 85%.
- The trail goes on the window in one pass with the axes and, without
  Auto Gain, the full-scale diamond. Auto Gain is
  `vector_auto_gain_step`, the same envelope as before.
- The M/S labels and the Corr readout are in the Cairo layer. While
  labels are on, it is redrawn 10 times a second so Corr stays live.

| Case (test loop is mono) | Cairo | GL |
|---|---|---|
| Defaults (labels, Corr) | 7.4% | 4.1% |
| Fire gradient, 3 px dots, 0.97 persistence | 7.9% | 4.3% |
| Transparent, fixed gain, no labels | 6.0% | 2.9% |

After 40 frames of identical stereo input, the Cairo and GL trails
match (solid, gradient with big dots, and transparent with the
diamond).
