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
- [ ] Phase 1 spike: Spectrum + Spectrogram on GL, measured
