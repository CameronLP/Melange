# Melange — Code Review & Fix Plan

- **Repo:** `~/Projects/Melange`
- **Branch:** `refactor/mini-viz-settings` (working tree clean)
- **Date:** 2026-11-28
- **Scope:** ~17.3k LOC Python · GTK4/Adwaita music visualizer (projectM renderer, Flatpak)

This document is the authoritative review **and** the plan for repair. It is
self-contained: findings (§1–§4), the decided fix strategy (§5), the phased
plan (§6), and sequencing (§7).

---

## Executive summary

The `refactor/mini-viz-settings` branch migrated ~1,900 lines of manual
settings-UI builders into a declarative descriptor system
(`kind_settings.py` / `mini_viz_settings.py`). The migration was **half-done**:
the descriptors became the UI's source of truth, but **persistence**
(`SAVED_SETTINGS`), **enum/choice constants**, and **rendering** were never
unified with them.

Consequences:

1. **Options were silently dropped** (Show Labels, Match Main Visualizer, X/Y
   Scale, Decay, frequency-bin count, pipes colors + a set of pipes behaviors).
2. **One behavior bug shipped** — peak-hold "Tint" writes enum values the render
   code doesn't understand, so it always falls back to a fixed multiplier.
3. **Persistence drifted** — two `SAVED_SETTINGS` definitions exist (one dead);
   two new settings don't save; ~15 orphaned attrs still save with no UI.
4. **Three crash/leak bugs** exist in the render path and window lifecycle.

The render/data-path code is otherwise solid: the shared FFT is correct, the
audio path is properly thread-confined to the GTK main thread, cairo surfaces
are released correctly, and the smaller modules are clean.

**Fix philosophy:** make inconsistency structurally impossible (single source of
truth per concern) rather than patching case-by-case.

---

## 1. Regression audit — options dropped by the migration

Compared pre-migration `aux_window.py` (`4fe2eb4^`) against the current
descriptors in `kind_settings.py`. The old builder rendered these options for
the kinds shown; the new descriptors omit them.

| # | Option | Dropped from | Old evidence | New state |
|---|---|---|---|---|
| R1 | Show Labels | xy, vectorscope, vu, peak, spectrogram | `aux_window.py:2092` (7 kinds) | only oscilloscope `kind_settings.py:297`, spectrum `:528` |
| R2 | Match Main Visualizer (`color_sync`) | spectrogram, terrain, waterfall | generic `color_sync` for all kinds | `color_group()` `:189`, but those kinds use custom `Colors` groups |
| R3 | X/Y Scale (`scope_scale_x/y`) | xy, vectorscope | `aux_window.py:2043-2089` | absent from `xy_scope_settings` `:313`, `vectorscope_settings` `:347` |
| R4 | Decay | vu, spectrum, peak | `aux_window.py:1592` | absent from all three descriptors |
| R5 | Frequency Bins / Ridge Points (`num_bars`) | spectrogram, terrain, waterfall | `aux_window.py:1310-1335` | only spectrum `num_bars` `:469` |
| R6 | Pipes band colors + Pulse Color | pipes | `aux_window.py:2532-2554`, `:2825-2844` | `pipes_settings` `:687` has no color group |
| R7 | Pipes Speed / Reactivity / Beat Rotation / Beat Zoom / Show Grid / Rotate Direction | pipes | `aux_window.py:2556-2900` | `pipes_settings` `:687` omits them |
| R8 | Peak Hold Color mode (Auto/Custom/**Main Visualizer**) | vu, spectrum, peak | `aux_window.py:1852-1890` | `peak_hold_group` `:115` has no `peak_hold_color_mode` |

**Orphaned state:** every dropped attr above is still consumed at render time
and (mostly) still in `SAVED_SETTINGS`, so its value is now frozen at default —
or stuck at a stale saved value — with no way to change it. The handlers survive
as dead-but-live code (e.g. `on_pipes_band_color_changed` `aux_window.py:1775`,
`on_scope_scale_x_changed` `:1941`). `on_scope_scale_x/y_changed` additionally
reference the deleted `self.scope_scale_*_value_label` (`:1944`, `:1951`) and
would raise `AttributeError` if ever re-wired.

---

## 2. Correctness bugs

| # | Severity | Location | Problem | Fix |
|---|---|---|---|---|
| C1 | High | `aux_window.py:2885` (callers `:2954-2984`) | `draw_peak_bar` receives `hold=None` when Peak Hold is off → `min(None, 1.0)` raises `TypeError` every frame. The VU path guards; the peak path doesn't. | Add a `hold_frac is None` guard, mirroring `draw_vu_bar`. |
| C2 | High | `mini_visualizer_base.py:416` vs `kind_settings.py:76`; render `aux_window.py:2278` | `PEAK_HOLD_TINT_CHOICES` defined twice with different keys (`brighter/same/dimmer` vs `white/meter/custom`); `peak_hold_draw_color()` hardcodes the old keys → every new choice falls through to `1.45`. | Unify to one model (§5, Decision 1). |
| C3 | Medium | `aux_window.py:3614` | `load_dvd_icon` calls `paintable.get_file()` on a possibly-`None` `lookup_icon()` result (symbolic icons missing on minimal themes); the `try/except` only catches `GLib.Error`. | `if paintable is not None:` guard (or widen except). |
| C4 | Medium | `aux_window.py:1297-1299` | `reset_to_defaults` replaces bounded `deque(maxlen=…)` with plain `list` → spectrogram/terrain/waterfall history grows unbounded after any reset. | `.clear()` the deque (or re-create with `maxlen`). |

---

## 3. Lifecycle & leak bugs (`window.py`)

| # | Severity | Location | Problem | Fix |
|---|---|---|---|---|
| L1 | High | `window.py:3724-3729` | `Adw.StyleManager.get_default().connect("notify::dark", …)` captures `self` on a process-wide singleton and is never disconnected → defeats the close-leak fix; later theme changes call methods on a destroyed window. | Store the handler id; `disconnect()` in `on_close_request`. |
| L2 | Medium | `window.py:6903-6926` | `pactl subscribe` subprocess + daemon thread never terminated on close; the `Popen` is a thread-local. | Store `Popen` + stop event on `self`; `terminate()` on close; make the thread exit. |
| L3 | Low | `window.py:2498-2501` | `flash_attention` timeout id not stored/cancelled → fires on a destroyed window. | Store the id; `source_remove` in `on_close_request`. |
| L4 | Low | `window.py:6738`, `:6924` | Pending `idle_add` callbacks race `destroy_and_dispose`'s `__dict__.clear()`. | `self._closing` guard or `getattr`-safe checks. |

---

## 4. Dead / half-migrated settings & structural issues

### Dead main-window settings

- **S1 (Medium)** — "Apply to Backgrounds" switch not persisted
  (`window.py:4936-4942` build; save at `:4232`; restore at `:4165`). The
  `sync_mini_bg` dropdown saves but the apply toggle doesn't, so global
  background sync silently disables after restart.
- **S2 (Medium)** — "Color Sampling Rate" control is dead twice over
  (`window.py:4961`; `projectm_view.py:521` hardcodes `0.5`). It is never saved
  and the renderer never reads it.

### Persistence drift (dual `SAVED_SETTINGS`)

- Two definitions exist: the hardcoded list `mini_visualizer_base.py:51`
  (imported and used at runtime) and `SAVED_SETTINGS = collect_saved_attrs(...)`
  in `kind_settings.py:780` (never imported → dead).
- Descriptor attrs **not saved**: `pipes_style`, `pipes_beat_sensitivity` (new
  settings reset every launch).
- Saved attrs **with no UI** (~15, excluding camera state): `decay`,
  `scope_scale_x/y`, `scope_gradient_direction`, `pipes_band_colors`,
  `pipes_pulse_color`, `pipes_speed_scale`, `pipes_reactivity`,
  `pipes_show_grid`, `pipes_beat_rotation_enabled`, `pipes_beat_zoom_enabled`,
  `pipes_rotate_direction`, `pipes_zoom`, `peak_hold_fall_rate`,
  `peak_hold_color_mode`, `gain`, `compact_mode`, `main_bg_plain`.
  (Camera attrs `*_azimuth`/`*_elevation`/`*_pan_x/y` legitimately persist
  without UI.)

### Other structural

- **`settings_rows` title collision** — the dict is keyed by `title`
  (`mini_viz_settings.py:138,152,315`), and "Style" appears twice for vu and
  spectrum (display `vu_style`/`spectrum_style` + peak-hold `peak_hold_style`).
  Latent mis-targeting; fix by keying on `attr`.
- **i18n not wired** — `po/LINGUAS` is empty, no `.po` files, and the new
  descriptors use bare strings (no `_()`) and are absent from `POTFILES.in`.
- **Oscilloscope "Time Base" semantics changed** — old scale was sample-based
  (`256..SCOPE_BUFFER_SAMPLES/2`), new is `1..20x` (`kind_settings.py:284`).
  Verify the render code interprets the value the same way.
- **Stale `TODO.md`** — several entries still reference the removed
  WebKit/Butterchurn/JS renderer.

### Verified clean (no action)

FFT (`real_fft_magnitudes`, bit-reversal, twiddle indexing), shared-FFT
aliasing, cairo/pixbuf surface lifecycle (`finish()` + release on close),
`preset_manager`, `now_playing`, `mirror_window`, `cursor_hider`, `main`,
`projectm_view`.

---

## 5. Fix strategy (decided)

### Decision 1 — peak-hold model: **single "Peak Color" choice**

Replace the two interacting controls with one `Choice`:

- **White** — fixed bright peak.
- **Meter Color** — peak follows the meter's segment color.
- **Custom** — use the `peak_hold_color` picker (shown only in this mode).
- **Main Visualizer** — use the main visualizer's brightest color.

Rewrite `peak_hold_draw_color()` to match. This drops the old
Brighter/Same/Dimmer intensity nuance (minor, and the source of C2). It also
restores the "match main visualizer" behavior for peak-hold (R8).

### Decision 2 — dropped options: **restore all, except `pipes_zoom`**

Restore R1–R7 (render support already exists for all of them; each is a
one-line descriptor). Retire **`pipes_zoom`** cleanly — it is redundant with
scroll/`zoom_view` camera zoom, so remove it from the save list and the render
reference rather than leaving it half-wired.

### Maintainability principle

> Every option is either (a) present in a descriptor **and** in the save list,
> or (b) fully absent from descriptor, save list, and render code. No
> in-between.

Enforced by deriving the save list from the descriptors (§6 Phase 3) plus a CI
check that asserts the derived list has no descriptor attr missing and no
save-list attr lacking a descriptor (outside the explicit camera list).

---

## 6. Phased plan

### Phase 0 — Correctness (small, low-risk, first)

1. C1: add a `hold_frac is None` guard in `draw_peak_bar`.
2. C2: implement the unified "Peak Color" model (§5, Decision 1).
3. C3: `if paintable is not None:` guard in `load_dvd_icon`.
4. C4: `.clear()` (or re-create `deque(maxlen=…)`) in `reset_to_defaults`.

### Phase 1 — Lifecycle / leaks

5. L1: store the `StyleManager` handler id; `disconnect()` in `on_close_request`.
6. L2: store `Popen` + stop event; `terminate()` on close; make the daemon
   thread exit.
7. L3: store / `source_remove` the `flash_attention` timeout.
8. L4: add a `self._closing` guard (or `getattr`-safe checks) in the idle
   callbacks.

### Phase 2 — Restore dropped options

9. Add descriptors back for R1–R7 (skip `pipes_zoom`).
10. Retire `pipes_zoom`: remove from save list + render reference.
11. Delete dead handlers for any remaining intentionally-retired option.

### Phase 3 — Unify persistence (single source of truth)

12. Replace `SAVED_SETTINGS` with
    `collect_saved_attrs(KIND_REGISTRY) ∪ CAMERA_ATTRS`; delete the hardcoded
    list.
13. Extend `LEGACY_ATTR_MAP` + `load_saved_settings` so stale values are
    migrated or safely ignored (no stuck settings).
14. S1: persist the "Apply to Backgrounds" switch.
15. S2: persist `color_sample_interval` **and** make `ProjectMView` read it
    instead of the `0.5` literal.
16. Add a CI/test assertion for the maintainability principle.

### Phase 4 — Structural, cleanup, i18n, perf backlog

17. Key `settings_rows` by `attr` (fixes the "Style" collision).
18. Verify oscilloscope "Time Base" semantics.
19. i18n: wrap descriptor titles in `_()`; add `kind_settings.py` +
    `mini_viz_settings.py` to `POTFILES.in`.
20. Prune stale `TODO.md` references.
21. Spectrogram perf (backlog): cache drawn history to an offscreen surface +
    append, instead of redrawing ~12,800 rects every frame (already noted in
    `TODO.md`).

---

## 7. Status & sequencing

Completed (committed):
- **PR1** — Phase 0 + Phase 1 (correctness + leaks).
- **PR2** — Phase 3 (persistence unification + S1/S2).
- **PR3** — Phase 2 (restore dropped options).
- Plus: progressive disclosure (`Adw.ExpanderRow`) for mini-viz toggle parents
  and the main window's Beat-Driven Cycle; Light/Dark/Transparent backgrounds;
  organization (Gradient Direction → Colors, terrain/waterfall palette colors,
  dvd regroup); palette "Custom" + Low/High Color reachable; peak-hold
  "Hold Line Thickness" under Peak Hold; a settings-effectiveness audit.

Remaining: the revised Phase 4 items below.

---

## 8. Plan review (2026-11-28)

A re-review of the plan against the render code. Method: compare every Scale
descriptor's range against its render use and the old builder; flag any default
outside its own range (silent clamp); check Choice defaults vs options.

**Confirmed real issues**
- **Oscilloscope "Time Base" — SEVERE.** Descriptor is `1–20` ("x") but the
  render treats it as a **sample count** (`count = min(scope_time_base, n)`,
  default 1024, buffer 4096; old range 256–2048). The slider clamps the display
  and, if touched, drops the scope to 1–20 samples. Fix: `min=256, max=2048,
  step=32`.
- **`freq_max` "Highest Frequency" — MINOR.** Descriptor max 20000 vs default
  `SAMPLE_RATE/2 = 22050`. Fix: raise max to 22050 or lower the default.

**Plan claims now stale**
- **Spectrogram perf is already fixed** — `update_spectrogram_image`
  (`aux_window.py:4320`) caches one pixel per cell into an offscreen image; the
  old ~12,800-fills/frame path is gone. Remove the perf backlog item (Phase 4 #21)
  and the `TODO.md` "Urgent: spectrogram lag" entry.
- **Cross-group expanders (Show Background / Lock to Window)** are not worth
  doing — children live in different groups. Keep `set_visible` gating.

**Benign range changes** (render tolerates them; confirm intentional):
`spectrogram_speed` (0.25–4 → 1–10), `vector_dot_size` (0.5–4 → 1–8),
`vector_persistence` (0.5–0.98 → 0–0.95), `terrain/waterfall_zoom` (0.4–3 →
0.25–4), `pipes_rotate_speed` (0–30 → 1–60), `color_ceiling` (0.1–1 → 0.5–2),
`pipes_fade_seconds` (0.2–4 → 0–5), `waterfall_height_scale` (0–1.5 → 0–2),
`xy_line_width` (0.5–5 → 0.5–6).

**Revised Phase 4**
1. Fix oscilloscope "Time Base" range (256–2048).
2. Fix `freq_max` max/default mismatch.
3. Prune stale `TODO.md` (spectrogram perf + WebKit/Butterchurn refs).
4. i18n (deferred — no translations yet).

