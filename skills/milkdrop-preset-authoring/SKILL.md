---
name: milkdrop-preset-authoring
description: Write, remix and debug MilkDrop 2 / projectM visualizer presets (.milk files). Use when asked for a MilkDrop or projectM preset, a "milk file", a music visualizer preset, or to change how an existing .milk preset looks or moves (colours, camera, beat reaction, flying-through/3D scenes, iTunes-classic-style smoke and waveforms).
---

# MilkDrop preset authoring

A `.milk` file is an INI-style text file that MilkDrop 2 (Winamp/WACUP) and projectM
both load. The user wants a **`.milk` file**, not a web page or a demo in another
technology. Deliver files in their presets folder, validated, with a credit header
when derived from someone else's preset.

## 0. Before writing anything: find a reference

The bar is the "Cream of the Crop" pack (projectM's default since 2022; in this
environment at `~/Projects/presets-cream-of-the-crop`, organised by category, e.g.
`Geometric/City`, `Geometric/Gears`, `Fractal`, `Waveform`, `Dancer`). Its presets are
effectively public domain.

1. `find <pack> -iname "*<subject>*"` and read the best match **in full**, especially
   `warp_*`, `comp_*` and `per_frame_*`.
2. Work out the technique before designing (see section 4). Many "3D" presets already
   fly a camera through a scene.
3. If a proven preset already does 80% of what is asked, **remix it**: change the camera,
   palette or beat logic with exact, minimal string edits, and keep its rendering.
   A from-scratch flat 2D imitation of a 3D preset will be (rightly) rejected.
4. Check the pack for how common any shader function is before relying on it:
   `grep -rlF "fmod(" --include=*.milk <pack> | wc -l`. If a function appears in 0 to 5
   files (for example `fmod(`, `reflect(`, `fwidth(`), write the maths out instead.

## 1. File skeleton

```
MILKDROP_PRESET_VERSION=201
PSVERSION=3            ; 2 = no loops; use 3 for loops/ray marching (3,500+ pack presets do)
PSVERSION_WARP=3
PSVERSION_COMP=3
[preset00]
fDecay=0.980000
fGammaAdj=1.800000
fShader=0.000000       ; keep 0: it is the legacy hue shader, NOT a "use comp shader" switch
zoom=1.000000 rot=0 cx=0.5 cy=0.5 dx=0 dy=0 warp=0 sx=1 sy=1   (one key per line)
fWaveAlpha=0.000000    ; hides the built-in wave when you draw custom waves
wavecode_0_enabled=1 ... wave_0_per_frame1=... wave_0_per_point1=...
shapecode_0_enabled=1 ... shape_0_per_frame1=...
per_frame_init_1=...
per_frame_1=...
per_pixel_1=...
warp_1=`<line>         ; shader lines start with a backtick
comp_1=`<line>
```

Rules that silently break presets:
- **Numbering must be contiguous** (`per_frame_1, _2, _3…`, `wave_0_per_point1, 2, 3…`).
  The reader stops at the first gap. Blank values (`per_frame_7=`) are legal spacers.
- Note the naming difference: `per_frame_N` has an underscore before N, while
  `wave_0_per_point5` and `shape_1_per_frame3` do not.
- No trailing comments after values on the same line.
- Integer flags (`nWaveMode`, `bAdditiveWaves`, `wavecode_0_bSpectrum`, `shapecode_0_sides`…)
  are written as integers, and floats as `0.000000`.
- Always write all four `wavecode_N_*` and `shapecode_N_*` blocks (disabled ones with
  defaults); tools and humans expect the full layout.

## 2. Equations (EEL)

Statements end with `;`. Useful built-ins: `sin cos tan atan2 abs sqrt pow sqr exp log min max
floor int sign rand(n) (integer 0..n-1) if(c,a,b) above(a,b) below(a,b) equal(a,b) bnot band bor
loop(n, …) megabuf(i) gmegabuf(i)`. User variables persist between frames.

Audio: `bass mid treb` (instant, ≈1 on average) and `bass_att mid_att treb_att` (smoothed).
Time: `time fps frame progress`. Pass values to shaders, waves and shapes via `q1…q32`.
Custom waves get `t1…t8` from their own per_frame code; per_point code sees
`sample` (0..1), `value1 value2` (left/right waveform, or spectrum when `bSpectrum=1`),
and writes `x y r g b a`. Shapes with `num_inst>1` see `instance`.

A good beat detector:
```
per_frame_init_1=lastbeat = 0; punch = 0;
per_frame_1=isbeat = above(bass, bass_att*1.2 + 0.1)*above(time - lastbeat, 0.3);
per_frame_2=lastbeat = if(isbeat, time, lastbeat);
per_frame_3=punch = max(punch*pow(0.88, 60/max(fps, 10)), isbeat);  // 1 on the kick, decays in real time
per_frame_4=q2 = punch;
```
Anything multiplied by `punch` "beats". Say so when a user asks why something pulses.
martin's presets use a resonator-bank tempo tracker (`gmegabuf` loop) that gives
smooth tempo-locked motion. Copy it verbatim when you need speed that follows the BPM.

Staying in sync: `bass_att` trails the music by a few hundred ms, so anything driven by it
(spike height, camera lurch, flashes) looks late. Drive reactions with
`bq = max(bass, bass_att)` instead: it jumps on the hit and releases smoothly. Write decays
as `x = max(x*pow(k, 60/fps), …)`, not `x*k`: heavy ray-marched presets can run at 20–30 fps,
where a per-frame decay hangs on twice as long.

Custom-wave `x y` have y pointing **up** (0 = bottom), while shader `uv` has y pointing
down. A comp-shader mirror such as `abs(uv - 0.5) + 0.5` keeps the bottom-right quadrant
of the texture, so a wave drawn only in the upper-right quadrant vanishes: draw the full
figure, or check which half the mirror keeps.

projectM already corrects custom-wave coordinates for the window's aspect ratio. Don't
scale x yourself (e.g. `x = 0.5 + cos(a)*0.6*r`): circles come out as ovals.

Reactivity: scale wave amplitudes by a level such as `amp = 0.45 + 0.55*bass_att + 0.3*mid_att`
(pass it in a q variable), add a small zoom kick and a brightness flash on `punch`, and
check the frames on and off the beat. With `bSpectrum=1` the values are small for sparse
signals; plain waveform loudness (`abs(value1)`) is the more robust thing to spike on.

Movement should be frame-rate aware where it matters: `dt = 1/fps` or `min(2/fps, time - t_prev)`.

EEL is **not** HLSL. It has no `frac`, `fmod`, `clamp`, `lerp`, `step` or `smoothstep`.
One unknown function makes projectM drop the whole equation block silently, and the
preset then "does nothing". Write `x - floor(x)` for frac, `min(max(x,a),b)` for clamp.

## 3. Shaders (HLSL, translated to GLSL by projectM)

```
warp_1=`sampler sampler_pw_noise_lq;          // declarations/functions go ABOVE shader_body
warp_2=`float hash(float2 p) { return frac(sin(dot(p, float2(127.1, 311.7)))*43758.5453); }
warp_3=`shader_body
warp_4=`{
warp_5=`    ret = tex2D(sampler_main, uv).xyz*0.97 - 0.004;
warp_6=`}
```
- **Warp** runs on the feedback buffer: read the last frame (`sampler_main`, `uv` already
  moved by zoom/rot/per-pixel motion; `uv_orig` = unmoved), write `ret`. Whatever it
  writes feeds the next frame. **Comp** turns that buffer into what's on screen and does
  not feed back.
- Decay explicitly in warp: `ret = ret*decay - small`. The subtraction stops 8-bit
  values from sticking as a permanent grey haze.
- `uv` origin is the **top-left** (uv.y grows downward). For "up is positive" use
  `0.5 - uv.y`. Custom-wave `y` is the other way round (0 = bottom).
- Aspect: `(uv - 0.5)*aspect.xy` gives square coordinates and `*aspect.zw` undoes it.
  `texsize.xy` is the size in pixels and `texsize.zw` is 1/size.
- Helpers: `GetPixel(uv)`, `GetBlur1/2/3(uv)` (blur textures are built automatically when
  used), `sampler_noise_lq/hq`, `sampler_pw_noise_lq` (point-sampled noise, for crisp
  random cells), `sampler_fw_main` (filtered and wrapping), `rand_frame`, `rand_preset`,
  `hue_shader`, `rad`, `ang`, and all audio variables and `q`s.
- Portability: write `dot(c, float3(0.333, 0.333, 0.333))`, not `dot(c, 0.333)`, and
  `lerp(float3(1,1,1), c, t)`, not `lerp(1, c, t)`. Keep `smoothstep(lo, hi, x)` with
  lo < hi, because a reversed edge is undefined in GLSL. Use `a - b*floor(a/b)` instead of
  `fmod`. Loops need PSVERSION 3. `break` is fine.
- projectM's HLSL parser is stricter than DirectX. Things that made a whole shader fail
  ("HLSL parsing failed", black screen): `bool` locals, the `!` operator, integer `%`,
  using a comparison as a number (`x*(a < b)`; write `step(a, b)`), a function parameter
  or local named like a built-in (`rad`, `ang`, `uv`, `time`, `bass`, `aspect`…), and any
  text after the shader's closing `}` (martin's files end with `written by martin` / `END`
  lines; MilkDrop ignores them, projectM does not, so strip them in remixes).
- `frac(sin(dot(p, k))*43758.5453)` hashes break when `p` gets large (cells × time,
  directions × 400): float `sin` loses precision and the "random" field turns into
  streaks or constants. Use a sin-free hash:
  `p3 = frac(p3*0.1031); p3 += dot(p3, p3.yzx + 33.33); return frac((p3.x + p3.y)*p3.z);`
- Noise textures: wrap coordinates with `frac()` (some builds clamp). `sampler_noisevol_hq`
  (3D, `tex3D`) is smooth and seamless in any direction; use it instead of `tex2D` with
  `atan2` or `rd.xz` (those give seams and vertical streaks).
- The feedback buffer is 8-bit: a height map stored in a channel clips at 1.0 into flat
  plateaus. Keep stored values inside 0..1.

## 4. Techniques that look good (and where to copy them from)

| Want | Technique |
| --- | --- |
| **Flying over a 3D scene** (cities, machinery, terrain) | martin's method (`Geometric/City/martin - city lights*`, `Geometric/Gears/martin - open machinery hazard`). The warp shader draws a **2D map** (height in one channel, lights/smoke in others). Per-frame code builds a camera (position `q11-13`, axes `q14-19`, travel `q5,q6`, pitch/yaw/heading `xang,yang,zang`). The comp shader `project()`s each screen ray onto the map and steps a few iterations of **relief mapping** to extrude heights, then lights it from height gradients. To make it "fly", change only the camera: speed, `pos_z` altitude, `xang` pitch toward the horizon, and banking via `dyang`. Raise `quality` slightly at flatter angles. |
| Rushing through space | Tunnel remap in comp (`t = (angle, 1/r + travel)`, mirror-wrapped), or a starfield: seed single bright pixels in warp and let `zoom > 1` (plus `zoom += k*rad` per pixel) streak them outward. |
| Flying through clouds/nebula | Volumetric march in the **warp** shader: ~30 steps through `fbm` of `tex3D(sampler_noisevol_hq)`, emission gas (red/teal/gold by a low-frequency noise) plus absorbing dust, a dithered start `t`, then `ret = lerp(prev, new, 0.4)` so the dither averages out over frames; comp adds bloom from `GetBlur1/2/3`. Light the gas from a few stars placed along the path. |
| Flying *through* terrain/space (things above and beside the camera) | Ray-march in comp (PS3): heightfield with a binary-search refine and soft shadows, or an SDF with domain repetition (`floor(p/cell)`, clamp the step to the cell wall). martin's 2D-map method cannot put geometry above the camera. |
| Synthwave grid | comp: `z = h/(horizon - y)`, grid lines from `frac(float2(x*z, z + travel))`, fog by z, a striped sun, sine mountains. |
| iTunes-classic look | Black background, rainbow custom waves (oscilloscope lines, rotating "propeller" lines, dot rings), warp `lerp(main, GetBlur1, ~0.45)` for smoke, zoom 1.02–1.05 out or 0.97 in with slow rot, comp glow `main + blur1*0.5 + blur2*0.4`, optional 2/4/8-way mirror. |
| Kaleidoscope | comp polar fold: `a = abs(a - seg*floor(a/seg) - seg/2)` then back to uv. |
| Liquid/marbling | warp: move uv along the curl of the blurred image, `uv + float2(-gy, gx)*k`. |
| Chrome | comp: treat blurred brightness as height, normal from its gradient, diffuse and specular. |
| Fire/colour cycling | map brightness through a palette, `0.5 + 0.5*cos(6.2832*(v + hue + float3(0, .33, .67)))`, with `hue` advanced per frame and jumped on beats. |

## 5. Workflow checklist

1. Find and read a reference in the pack (section 0). Decide: remix, or write new.
2. For a remix, copy the file and apply **exact-string edits** (assert each matches once).
   Add a header comment saying whose preset it is, what was kept, and what changed.
3. For new presets, consider a small generator script (a Python dict per preset with
   defaults filled in) so the boilerplate and numbering are always right.
4. Validate the structure (contiguous numbering, no empty non-equation values). If a
   validator exists in the repo (here `tools/presets/validate.py`), run it on everything.
5. Render-test, and **look at the frames**. Structure checks catch neither shader errors
   nor ugly output. Test on current projectM (4.x): old builds such as the 3.1 flatpak
   fail on presets that 4.x and MilkDrop run fine, martin's 3D ones included. If the repo has
   `tools/presets/render.sh` (libprojectM 4, offscreen, synthetic beat), run it: it prints FAIL for
   any equation or shader that did not compile (projectM otherwise falls back silently)
   and writes frames at several times. View frames from several times, since cameras
   wander and audio-driven effects change. If you could not render, say so plainly.
6. Name files in the repo's convention (e.g. kebab-case under `presets/<Category>/`).
