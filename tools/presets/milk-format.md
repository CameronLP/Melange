# The `.milk` preset format

A MilkDrop preset is a plain-text, INI-style file. The same file loads in
**MilkDrop 2** (Winamp/WACUP) and **projectM**. This document is a practical
reference, distilled from real presets (including the "Cream of the Crop"
pack) and the MilkDrop 2 preset-authoring guide.

---

## File structure

A `.milk` file looks like this (abridged):

```
MILKDROP_PRESET_VERSION=201
PSVERSION=2
PSVERSION_WARP=2
PSVERSION_COMP=2

[preset00]
fRating=3.000
fDecay=0.980
per_frame_1=rot = rot + 0.01*sin(time*0.31);
per_pixel_1=r = r + 0.08*sin(rad*12 - time*0.5 + bass*6);
```

- **Top-level keys** (`MILKDROP_PRESET_VERSION`, `PSVERSION`, …) are optional
  file metadata. `MILKDROP_PRESET_VERSION=201` is the current preset version.
- **`[preset00]`, `[preset01]`, …** — one section per preset. A single file
  may contain multiple presets.
- **`key=value`** — settings. Keys are case-sensitive.
- **Comments** — any line without an `=` is ignored, so `;`, `//`, and `#`
  lines all work as comments. Do **not** put comments after a value on the
  same line (they'd be read as part of the value).

---

## Preset parameters

Only the most-used keys are listed here. Omitted keys fall back to defaults.

### Appearance & feedback

| Key | Meaning |
| --- | --- |
| `fRating` | 0–5 rating (displayed in the UI) |
| `fGammaAdj` | gamma correction; 1.0 = linear |
| `fDecay` | frame decay, 0–1; values near 1 make trails persist |
| `fVideoEchoZoom` | zoom applied to the video echo |
| `fVideoEchoAlpha` | video echo opacity; 0 = off |
| `nVideoEchoOrientation` | echo orientation (0–3) |

### Waveform

| Key | Meaning |
| --- | --- |
| `nWaveMode` | waveform shape; 0 = off, 1–7 = various shapes |
| `bAdditiveWaves` | 0/1 — additive blending |
| `bWaveDots` | 0/1 — draw dots instead of lines |
| `bWaveThick` | 0/1 — draw thick lines |
| `bModWaveAlphaByVolume` | 0/1 — modulate alpha by volume |
| `bMaximizeWaveColor` | 0/1 — boost wave color brightness |
| `bTexWrap` | 0/1 — texture wrapping |
| `bDarkenCenter` | 0/1 — darken the screen center |
| `bRedBlueStereo` | 0/1 — red/blue stereo |
| `bBrighten` / `bDarken` / `bSolarize` / `bInvert` | 0/1 post effects |
| `fWaveAlpha` | wave opacity |
| `fWaveScale` | wave scale |
| `fWaveSmoothing` | smoothing, 0–1 |
| `fWaveParam` | misc parameter; meaning depends on `nWaveMode` |
| `fModWaveAlphaStart` / `fModWaveAlphaEnd` | alpha envelope for volume-modulated waves |

### Warp

| Key | Meaning |
| --- | --- |
| `fWarpAnimSpeed` | speed of the animated warp |
| `fWarpScale` | strength of the warp |
| `fZoomExponent` | exponent used by `zoom` |
| `fShader` | Legacy MilkDrop 1 blend amount for its built-in pixel shader; leave at 0. It does not turn `warp_N`/`comp_N` on or off |

The transform keys below are the built-in warp. They are also **writable from
per-frame equations**, which is how most presets animate the motion:

| Key | Meaning |
| --- | --- |
| `zoom` | zoom |
| `rot` | rotation (radians) |
| `cx`, `cy` | warp center |
| `dx`, `dy` | offset drift |
| `warp` | warp amount |
| `sx`, `sy` | stretch |

### Wave color / position

| Key | Meaning |
| --- | --- |
| `wave_r`, `wave_g`, `wave_b` | waveform color |
| `wave_x`, `wave_y` | waveform position |

### Borders & motion vectors (advanced)

- **Outer/inner border:** `ob_size`, `ob_r`, `ob_g`, `ob_b`, `ob_a` and
  `ib_size`, `ib_r`, `ib_g`, `ib_b`, `ib_a`.
- **Motion vectors:** `nMotionVectorsX`, `nMotionVectorsY`, `mv_dx`, `mv_dy`,
  `mv_l`, `mv_r`, `mv_g`, `mv_b`, `mv_a`.
- **Custom border (`b1*`/`b2*`/`b3*`):** `b1n`, `b2n`, `b3n`, `b1x`, `b2x`,
  `b3x`, `b1ed`, … control three border points. Exact semantics vary by
  version; treat these as undocumented internals.

---

## Custom waves and shapes

Custom waveform and shape instances are stored as `wavecode_N_*` and
`shapecode_N_*` keys (0-based `N`).

- `wavecode_N_enabled`, `_samples`, `_sep`, `_bSpectrum`, `_bUseDots`,
  `_bDrawThick`, `_bAdditive`, `_scaling`, `_smoothing`, `_r`, `_g`, `_b`, `_a`
- `shapecode_N_enabled`, `_sides`, `_additive`, `_thickOutline`, `_textured`,
  `_num_inst`, `_x`, `_y`, `_rad`, `_ang`, `_tex_ang`, `_tex_zoom`, `_r`,
  `_g`, `_b`, `_a`, `_r2`, `_g2`, `_b2`, `_a2`, `_border_r`, `_border_g`,
  `_border_b`, `_border_a`

---

## The equation pipeline

Expressions are `;`-separated statements stored under numbered keys. MilkDrop
reads them in order and stops at the first missing number — so **keep the
numbering contiguous** (a gap silently drops the rest). Empty values are legal
spacers (e.g. `per_frame_4=`).

| Key | When it runs | Typical use |
| --- | --- | --- |
| `per_frame_init_N` | once, when the preset starts | initialize custom variables |
| `per_frame_N` | once per frame | update warp params, registers, custom vars |
| `per_vertex_N` | once per mesh vertex | deform the mesh (`x`, `y`) |
| `per_pixel_N` | once per pixel | set the output color (`r`, `g`, `b`) |

Example:

```
per_frame_1=rot = rot + 0.010*sin(time*0.31);
per_frame_2=zoom = 1.0 + 0.08*sin(time*0.23);
per_pixel_1=r = r + 0.08*sin(rad*12 - time*0.5 + bass*6);
```

You may invent your own variable names inside equations (e.g. `zm`, `num`,
`bass_thresh`) and they persist for the frame. The predefined `q1`–`q8` and
`t1`–`t8` are also available.

### Common variables

| Variable | Available in | Meaning |
| --- | --- | --- |
| `time` | all | seconds since the preset started |
| `frame` | all | frame counter |
| `fps` | all | frames per second |
| `progress` | all | 0–1 progress through the preset's run |
| `bass`, `mid`, `treb` | all | instantaneous low/mid/high band levels |
| `bass_att`, `mid_att`, `treb_att` | all | attack-smoothed band levels |
| `x`, `y` | vertex/pixel | grid position (0–1) |
| `rad`, `ang` | vertex/pixel | polar distance/angle from center |
| `r`, `g`, `b`, `a` | pixel | current pixel color (write to output) |
| `reg00`–`reg99` | frame (write) / vertex+pixel (read) | per-frame registers |
| `q1`–`q8`, `t1`–`t8` | all | custom variables |
| `zoom`, `rot`, `warp`, `cx`, `cy`, `sx`, `sy`, `dx`, `dy`, `decay`, `gamma` | frame | preset params (read/write in per-frame) |

### Common functions

`sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `abs`, `floor`, `ceil`, `sqrt`,
`pow`, `log`, `min`, `max`, `sign`, `sigmoid(x,mix)`, `rand(n)`, `srand(n)`,
`if(cond, then, else)`, `equal(a,b)`, `above(a,b)`, `below(a,b)`.

`equal`/`above`/`below` return `1` or `0`, so they read naturally in
expressions like `equal(frame % 6, 0)`.

---

## Shaders (MilkDrop 2 / projectM)

With `PSVERSION` 2 or higher, `comp_N` (if present) replaces the built-in
composite step and `warp_N` (if present) replaces the built-in warp.
`fShader` has nothing to do with this; leave it at 0.

Shader source is split across consecutive numbered keys, one line per key, and
each value is prefixed with a backtick (`` ` ``):

```
warp_1=`shader_body
warp_2=`{
warp_3=`    ret = tex2D(sampler_main, uv).xyz * 0.5;
warp_4=`}

comp_1=`
comp_2=`shader_body
comp_3=`{
comp_4=`    float3 crisp = tex2D(sampler_main, uv).xyz;
comp_5=`    float3 blurry = GetBlur1(uv);
comp_6=`    ret = abs(crisp + blurry) * 32;
comp_7=`}
```

Notes:

- Body is wrapped in `shader_body { … }`; assign the output color to `ret`.
- `uv` is the 0–1 texture coordinate; `rad`, `ang` are its polar form.
- The frame texture is sampled with `tex2D(sampler_main, uv)`.
- `GetBlur1(uv)`, `GetBlur2(uv)`, `GetBlur3(uv)` return progressively blurrier
  samples of the frame.
- All audio uniforms (`bass`, `mid`, `treb`, …) and preset params are available.

> **Sampler names differ between renderers.** The `sampler_main` name above is
> projectM's. MilkDrop 2 (HLSL) may use its own sampler names; check the
> bundled/default shaders of your target renderer if a shader fails to compile.

---

## Renderer differences

- **MilkDrop 2** (Winamp/WACUP) is the reference implementation; its HLSL
  shaders use slightly different sampler/helper names than projectM.
- **projectM** translates the same files to GLSL. The "Cream of the Crop" pack
  in `~/Projects/presets-cream-of-the-crop` is projectM-tested.
- Presets that only use **equations** (no `warp_N`/`comp_N`) are the most
  portable across both renderers.

## Further reading

- MilkDrop 2 preset-authoring guide (Geiss's original documentation).
- The `presets-cream-of-the-crop` collection — a large set of real-world
  examples to read and learn from.
