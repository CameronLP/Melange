# TODO

## Urgent

- [x] **PERF (resolved 2026-11-28)**: Spectrogram lag — fixed by caching the
      drawn history to an offscreen image (`update_spectrogram_image`: one pixel
      per cell, newest column appended) instead of re-filling ~12,800 rects every
      frame. The FFT is already throttled to the 50ms column rate; the
      spectrum+spectrogram "double FFT" question is minor (each FFT is throttled
      and cheap at FFT_SIZE 2048).
- [x] **BUG**: In fullscreen, if the mouse cursor comes to rest over
      the window (rather than moving off it or leaving entirely), the
      toolbar/cursor never auto-hides. Reported by the user, not yet
      investigated. The auto-hide path is `mouse_move` ->
      `reveal_toolbar` (arms a 3s `hide_timer`) -> `hide_toolbar`
      (window.py) - `mouse_move` only resets that timer on genuine
      cursor movement (a `MOVEMENT_THRESHOLD_PX` guard specifically
      added to ignore WebKit's ~60Hz synthetic motion-event replay at
      the last real cursor position, see the comment above it), so a
      *stationary* cursor shouldn't keep re-arming the timer and
      `hide_toolbar` should still fire on its own. Likely candidates:
      `mouse_over_toolbar` getting stuck `True` (set by
      `toolbar_enter`, cleared by `toolbar_leave` - if the cursor is
      resting somewhere that fires enter without ever firing leave,
      `hide_toolbar` returns early every time), or the motion
      controller/hit-testing behaving differently over the WebKit
      surface specifically in fullscreen. Not yet reproduced or
      root-caused in this environment.
      - 2026-12-20: fixed (PR #40), confirmed by the user on the real
        desktop. The header
        bar's reveal ignored motion under 1 px (set for WebKit, which
        is gone) while FullscreenCursorHider ignores under 3 px: when
        the pointer went idle and the header bar hid, GTK's small
        synthetic motion event for that layout change brought the
        header bar and floating buttons straight back, with the pointer
        still hidden. Both use the 3 px threshold now;
        tools/headless-tests/autohide.py checks it (main fails it).
- [ ] Look for any remaining audio-visual latency/lag - the PCM AudioWorklet's unbounded sample queue (main.js) was found and fixed (capped at 50ms, see Done), which was the most likely source of the originally reported ~0.5s pause/resume delay. Not yet re-verified end-to-end, and there are other unexamined points earlier in the pipeline that could still add lag: GStreamer buffer/latency-time on the capture pipeline (start_system_audio, window.py), GLib.idle_add scheduling in on_audio_sample, and WebKit's evaluate_javascript IPC round-trip for each chunk.
      Update 2026-11-24: the JS/AudioWorklet path is gone (Butterchurn
      removed); audio now goes GStreamer -> one bounded buffer ->
      projectm_pcm_add_int16 on the next frame. Re-check latency against
      that path.
      - 2026-12-20: found a big one, on the output side: Bluetooth.
        Reported as the Utah Teapot "not reacting in sync with the bass"
        on AAC earbuds. PipeWire reports 195 ms latency for that sink
        (pactl says 0); Melange taps the sink's monitor, before that
        delay, so every visualizer ran ~0.2 s *early*. Now Match Output
        Delay (default on) reads the sink's Latency param via pw-dump and
        holds captured audio back by it, plus Extra Delay. The capture
        side itself (pipewiresrc quantum, bounded buffer) still unmeasured.
- [ ] **Reactivity slider doesn't visibly do anything** (Preferences >
      Visualizer, PRs #26/#27/#35). User report 2026-12-20: changing it makes
      no visible difference, while Sensitivity clearly works. Kept for now.
      How it works: `_bass_level()` (projectm_view.py) measures bass below
      250 Hz with a 512-point FFT, and `reactivity_gain` scales the PCM
      around a ~4 s running average, normalised so the typical level stays
      the same (#27). Probe measurements showed projectM's bass/bass_att do
      move, but evidently not enough to see. Options: make it act like
      Sensitivity but only on beats (scale the PCM harder on detected
      transients), widen the range past 3x, or remove it. Note
      `projectm_set_beat_sensitivity` is a no-op in projectM 4.1.8 (stored,
      never read), so it can't be built on that.
- [ ] Some presets still don't seem to react much to audio - real bugs affecting reactivity have already been found and fixed (mono/stereo interleaving corruption, PCM worklet chunk truncation, unbounded queue latency - see Done), but the complaint has resurfaced since. Worth checking again whether this is a genuine remaining bug or just preset-design diversity (many community MilkDrop/Butterchurn presets are deliberately more ambient/subtle than others) - not yet determined which.
      Update 2026-11-24: now on native projectM with the original .milk
      presets - the Butterchurn converter is no longer a possible cause.
      Re-check with projectM.
- [ ] **UNRESOLVED**: mirror window (mirror_window.py, see Done for
      the feature itself) shows broken/frozen content when maximized
      on a specific real setup - a 1080p secondary monitor rotated 90
      degrees. Confirmed (via the user, since this environment has no
      rotated monitor to test against): the primary window maximizes
      correctly on that same screen, and the mirror *window itself*
      resizes to the correct dimensions - only the mirrored picture's
      content breaks. A related, separate symptom was also reported
      and fixed with higher confidence: clicking the mirror while
      maximized made the picture go blank/grey, traced to
      `on_window_drag_pressed` calling `begin_move()` on an
      already-maximized surface (a meaningless request) - now skipped
      whenever `is_maximized()` is true.

      For the freeze itself, three targeted fixes were tried, each
      confirmed (via temporary debug instrumentation) to fire
      correctly with no errors, and each reported as insufficient on
      its own:
      1. `notify::maximized` -> recreate the `Gtk.WidgetPaintable`
         outright (`refresh_paintable`) rather than just
         `queue_draw()` - a plain redraw request was tried first and
         confirmed not to help, hence the stronger reset.
      2. `notify::scale-factor` -> same reset, added defensively for
         monitor changes generally, not confirmed relevant to this
         specific report.
      3. `notify::is-active` -> same reset, added because the user
         directly observed that clicking a *different* window (so the
         frozen mirror loses active state) unfroze it on its own, with
         no maximize/scale-factor change involved.
      A fourth approach - an unconditional `refresh_paintable()` every
      2 seconds via a timer, as a guaranteed self-healing fallback
      regardless of the exact trigger - was tried and explicitly
      confirmed by the user to still not fix it, then removed per
      their request rather than left in as dead weight.

      All three signal-based triggers above are still in place (they
      don't hurt, and might help *some* cases even if not this exact
      one). What's not yet tried: this could be a WebKitGTK/Mesa/
      Wayland-compositor-level interaction with rotated output
      transforms specifically (not a GTK-widget-level state GTK
      itself exposes a signal for at all, which would explain why
      every GObject-property-notify-based trigger has come up short),
      in which case no amount of `Gtk.WidgetPaintable`-recreation
      timing is the real fix - something more fundamental (e.g.
      forcing the mirror window's GDK surface itself to fully
      reallocate, or moving away from WidgetPaintable-based mirroring
      for this case) would be. Genuinely blocked on further progress
      without either access to a rotated-output setup to test against
      directly, or a way to capture WebKit/Mesa/Mutter-level logs from
      that specific machine at the moment it happens.

## In progress / not started

### Melange's own presets (`presets/`, generators in `tools/presets/`)

- [ ] **Keep improving the presets we added.** Regenerate with
      `python3 tools/presets/make_presets.py` (and `make_city.py`,
      `make_worlds.py`, `make_machinery.py`), then `validate.py` and
      `render.sh`, and look at the frames. projectM drops a broken shader
      without an error. Known weak spots so far:
      - Beat sync: in real music, check that the 3D ones land on the kick
        now that they use `max(bass, bass_att)` and real-time decays (PR
        #64). Next step: swap in martin's adaptive beat detector (from
        "open machinery hazard") for the simple `bass > bass_att*1.2`
        one in `BEAT`. `make_city.py` / `make_worlds.py` presets didn't
        get the sync changes.
      - Frame rate: heavy ray-marchers (Tokyo Expressway, KIFS
        Megastructure, Gothic Cathedral, Black Hole Infall) may run under
        30 fps and lag. Measure, then cut march steps or detail.
      - Gothic Cathedral: the vault is too dark. Megastructure Lattice is
        busy. Starfield Warp is plain.
      - Ferrofluid Spikes/Twins: faint seams where the spike grid wraps
        around the blob (cube-map face edges).
      - Disco Kiss: lip shape could be fuller and more sculpted. Backrooms:
        add a wandering route (turns into side rooms) and more room
        variety.
      - Tokyo Expressway: still check in real use for glitches at long
        range (sky/building moiré was fixed by capping the hit epsilon).
      - Classics: compare against the original iTunes visualizer for feel.
      - `skills/milkdrop-preset-authoring/SKILL.md`: add that projectM
        already aspect-corrects custom waves (don't scale x by 0.6) and the
        `max(bass, bass_att)` beat-sync rule.

### Requested 2026-11-25

      - 2026-12-20: new report on the same setup: maximized, the mirror's
        header bar hid, came back and hid again every few seconds,
        forever. Cause: the mirror's mouse_move had no small-motion
        filter, so GTK's synthetic motion event for the header bar's own
        hiding revealed it again. Fixed with the same 3 px threshold as
        the main window (autohide.py). The broken/frozen picture above
        hasn't been seen again in this report; leave this open until
        it's confirmed gone.
- [ ] Use the collapsible expander row (`Adw.ExpanderRow`) for progressive
      disclosure in the *main window's* settings too, matching the mini
      visualizers' settings dialogs (`mini_viz_settings.py`). Candidates:
      the Visualizers > Background group (where "Apply to Backgrounds"
      reveals the sync controls) and any Preferences row whose children
      depend on a parent toggle. Keeps one consistent disclosure pattern
      app-wide instead of a separate show/hide style in window.py.

- [ ] Restore X Scale / Y Scale for the X-Y and Vector scopes (dropped in
      the declarative migration). The attrs `scope_scale_x`/`scope_scale_y`
      are still read by the render code but have no settings row; add a
      Scale (0.25–3.0, default 1.0) to `xy_scope_settings` and
      `vectorscope_settings`. Part of the "restore dropped options" pass.

- [ ] Move the Peak meter's "Hold Line Thickness" (`peak_line_thickness`)
      out of Display into the Peak Hold section — it only affects the hold
      marker, and only when Peak Hold is on.

- [ ] Peak Hold's "Style" (Line/Outline/Filled) only applies to LED-style
      meters, so it does nothing on the Peak meter or bar/needle VU. Hide
      it except when VU/Spectrum are in LED mode (or drop it to a single
      line style).

- [x] Peak meter "Reverse Colors" doesn't work — the shared `reverse_colors`
      toggle has no effect on the Peak meter (investigate why; likely the
      peak rendering path never reads `reverse_colors`).
      - 2026-12-20: fixed, and it wasn't only the Peak meter: Reverse
        Colors changed nothing on screen for any kind coloring through
        mode_color (Peak, VU, Spectrum, the scopes; Cairo and GL). While
        a frame draws, color_mode is the effective palette, already
        reversed, and mode_color flipped the level a second time.
        rev2.py only checked the palette table, so it never noticed;
        tools/headless-tests/reverse.py checks the drawn colors.

- [ ] Review the Color Style group's organization and its show/hide
      (appearing) patterns across *all* mini-visualizers for consistency —
      which sub-settings appear for each style (solid/classic/gradient),
      and whether the grouping reads the same in every kind.

- [x] Restore the Pipes per-band color pickers (`pipes_band_colors`, a list
      of four Gdk.RGBA) — needs a list-aware color descriptor (or splitting
      into four attrs), since the current `Color` setting only sets a whole
      attribute.
      - 2026-12-19: Pipes was removed (docs/mini-viz-gl-rewrite.md, PR
        #31), so there's nothing to restore.

- [ ] With the main visualizer off (menu > Main Visualizer), the window
      should act like an ordinary window, since there's nothing to show:
      - the title bar drops the preset name. Likely: build_window_title()
        returns just "Melange" when main_visualizer_on is False (same as
        Show Preset Name in Title off), and main_visualizer_changed()
        refreshes the title;
      - the fullscreen button is disabled (and F11 does nothing);
      - the title bar stays put instead of auto-hiding (no
        hide_toolbar / pointer-hide while off), and Hide Controls is
        unavailable.
- [ ] Sort (or filter) presets by colour? - requested idea, not
      designed. Melange only learns a preset's colours by playing it, so
      options: record each preset's sampled palette (the 32x32 frame
      sampling the mini visualizers use) the first time it plays and
      offer "sort/filter by colour" over the ones seen so far; or render
      every preset offscreen once in the background to build the index
      (slow: ~9,800 presets). A colour filter ("show reddish presets")
      may be more useful than a sort.
- [x] **Resolved 2026-11-25:** meant the file picker for a .milk file -
      it already existed (Load Preset..., Ctrl+O, and the Browse tab's
      button) but was hard to find; now also in the main menu and the
      right-click menu. Opened presets now sit under "Your Presets" at
      the top of the Browse tree and are remembered between launches
      (user-presets.json; missing files dropped). Still to do: a way to
      remove one from Your Presets [done 2026-11-25: the − button on its
      row]. The other ideas below stay open.
      "File open preset selector" - requested, waiting on which of
      these is meant (Load Preset... / Ctrl+O already opens a file
      chooser for single .milk files):
      - open a folder of your own presets, shown in the preset browser
        as its own section with its subfolders as a tree, remembered;
      - let Load Preset... pick several files at once (queue/play them);
      - a bigger, separate file-chooser-style window for browsing and
        searching all presets (the sidebar is narrow);
      - preview a preset on the visualizer while browsing, before
        choosing it.
- [ ] **Mini visualizer refactor** (agreed 2026-11-25: restructure, not
      rewrite - same drawing and behaviour, every setting/saved file/
      shortcut unchanged; one step per PR, existing headless tests as
      the safety net).
      - [x] Step 1 (PR #13): src/mini_visualizer_base.py with
            MiniVisualizerWindow - the shared methods (settings sidebar/
            page/separate window, row builders, saving, backgrounds,
            colour matching, header auto-hide/Compact, fullscreen,
            window drag, drawing helpers) and shared module pieces
            (palettes, choices, persistence, sizes, titles), moved
            unchanged by script. AuxVisualizerWindow inherits from it.
      - **2026-12-19: superseded by the GPU rewrite,
        docs/mini-viz-gl-rewrite.md** (Cairo drawing was ~84% of a
        core; kinds move to GL shaders one by one, Pipes removed,
        Terrain merged into Waterfall). Steps 2-3 below are folded
        into it; kept for the reasoning.
      - [ ] Step 2: one class per kind (vu.py, peak.py, spectrum.py,
            spectrogram.py, oscilloscope.py, xy.py, vectorscope.py,
            terrain.py, waterfall.py, pipes.py, dvd.py), each holding
            only its own state, settings and drawing, with a small 3D
            base (camera, pan/zoom, fit_3d_view, axes, Center/Reset View,
            auto-rotate) shared by Terrain/Waterfall/Pipes. Split the
            756-line __init__: the base builds the window chrome and
            shared state, then calls a per-kind hook, then builds the
            settings. Move the still-mixed methods (on_key_pressed, the
            right-click menu, push_audio, update_row_sensitivity,
            settings_changed, frame_rate_changed, reset_to_defaults,
            load_saved_settings migrations, apply_effective_colors) so
            the base never mentions a specific kind. AuxVisualizerWindow
            becomes a factory (kind -> class) so window.py is unchanged.
      - [ ] Step 3: settings declared, not hand-built - each kind lists
            its settings once (e.g. Slider("Decay", "decay", 0.5, 0.99),
            Switch, Choice, Color), and the settings rows, SAVED_SETTINGS,
            defaults/reset and the ~67 on_*_changed handlers all come
            from that list. Replaces the 1,538-line
            build_settings_controls.
      - [ ] Step 4: one shared audio analysis (FFT) for all open mini
            visualizers instead of per window (see the shared-FFT
            entries below).
      Test scripts used for this (headless, isolated config) were in
      the session scratchpad: auxfuzz (every control of every kind),
      persist, colors, bg, pan, sw, toggle, osc, peak, square, fit,
      vstest, rev2. Worth turning into a checked-in tests/ suite in
      step 2 so they survive the session.
- [x] **Done 2026-11-25** (Esc and F9).
      Main window: quicker ways to close the sidebar - requested, then
      decided (2026-11-25) against closing it on a click in the
      visualizer: in wide windows the sidebar is pinned beside the
      visualizer on purpose (adjust while watching), and a stray click
      or a window drag would make it vanish mid-adjustment. Narrow
      windows already close it on an outside click (it overlays there).
      Instead:
      - Esc closes the sidebar when it's open (otherwise Esc still
        leaves fullscreen);
      - F9 toggles it (GNOME's usual sidebar shortcut, e.g. Files),
        listed in Keyboard Shortcuts;
      - the title-bar toggle stays.
- [x] **Done 2026-11-25: removed.**
      Found while writing the README: data/web/ (app.js, index.html,
      main.js) is the old Butterchurn page - nothing installs or loads
      it any more, so it can go.
- [x] **Done 2026-11-25: real summary, description, developer, links, screenshots, release, branding; desktop file categories/keywords too. Validates with appstreamcli.**
      Found while writing the README: the AppStream metainfo
      (data/com.cameronlp.Melange.metainfo.xml.in) still has template
      placeholders ("Keep the summary shorter...", "Developer name") -
      needs a real summary, description, developer, screenshots
      (docs/screenshots/) and releases before any Flathub submission.
- [x] **Done 2026-11-25: removed all three (portals are reachable without a talk-name; --device=dri covers the GPU); rendering, audio capture and Now Playing re-tested.**
      Permissions: --device=all and the two portal talk-names came from
      the initial template with no known use (README says so) - check
      whether Melange still needs them and drop what it doesn't.
- [x] **Done 2026-11-25** (README rewritten after ~/Projects/twine's, new
      docs/screenshots/).
      More comprehensive README, "like Twine" - requested as a model
      for depth/structure. Ties in with the NEXT README entry below
      (screenshots + logo); worth doing as one piece.
- [x] **Done 2026-11-25 (PR #10).**
      Fullscreen: the title bar should disappear at the same moment as
      the pointer and the floating buttons. Today the pointer and
      buttons go after 2 s still (FullscreenCursorHider.on_hide ->
      set_nav_arrows_visible(False), window.py), but the header waits
      for Hide Delay (3 s default, or Never). Likely fix: in that same
      on_hide, also hide the header (respecting mouse_over_toolbar /
      menu_open) when fullscreen.
- [x] **Done 2026-11-25 (PR #10).**
      Now Playing placeholder (the icon shown when there's no artwork)
      should take the same color as the text (Text Color setting).
- [ ] More projectM settings? - open question; see the existing
      "rendering settings for projectm" entry. Candidates from the
      libprojectM 4 API: hard-cut sensitivity/duration, soft-cut
      duration, beat sensitivity, aspect correction, preset duration.
- [x] **Done 2026-11-25 (PR #10).**
      Framerate (Preferences > Audio & Rendering): add a real 60 FPS
      step - the slider runs 10-60 and 60 means "Uncapped"
      (build_framerate_control, window.py), so it jumps from 59 FPS
      straight to uncapped. E.g. range 10-61 with 61 = Uncapped.
- [x] **Done 2026-11-25 (PR #10).**
      Setting to show the visualizer's name in the title bar (the main
      window title is the preset name today).
- [x] **Done 2026-11-25 (PR #10).**
      Option to change preset when the song changes (Now Playing
      already watches MPRIS track changes - could trigger next/random
      preset, maybe respecting Lock).
- [ ] Mini visualizers that stop shrinking before the window does -
      mostly fixed 2026-11-25 (Spectrum bars/labels, Spectrogram
      labels, meter layouts, DVD logo, Peak scale). Still left from the
      overflow check: Pipes' 3D view reaches ~6-8 px past the left edge
      at its narrowest sizes, Peak 1 px. Re-check on the real desktop
      for anything else that won't shrink.
      - 2026-12-20: the real desktop found one: the header bar (see the
        VU Needle entry), fixed. Pipes is gone.
- [ ] Draw images with the X-Y Scope? (oscilloscope-art) - see the
      existing "Tunable X-Y Scope that can write text/draw images"
      entry; same idea, requested again.
- [x] Fix VU meter Needle mode - reported broken, not investigated
      yet (no details on what's wrong). Note: needles now stack
      vertically in tall windows (draw_meter_pair_stacked) - check that
      layout too.
      - 2026-12-20: screenshots showed the needles themselves were fine:
        in a narrow window (~125 px) both dials were cut in half on the
        right, as were the right LED meter and the header's Close
        button. The header bar couldn't shrink below its buttons (166
        px; 206 px with the fullscreen button), and the visualizer was
        laid out at the header's width and clipped. Narrow windows
        (under 260 px) now keep only Settings and Close in the header
        (92 px). tools/headless-tests/narrow.py checks every width from
        100 to 300 px (main overflowed at all of them up to ~200 px).
- [x] New mini visualizers: Amiga Boing ball and the Utah teapot.
      - 2026-12-20: Boing Ball done (src/kinds/boing.py; Cairo, on its
        own timer like DVD Bounce): a checkered ball bouncing in front
        of a grid, spinning as it rolls; music raises the bounce and
        speeds the spin. tools/headless-tests/boing.py. The teapot is
        next.
      - 2026-12-20: Boing Ball options, all off by default: Style
        (Classic facets / Smooth: round outline, finer shading, a
        gloss highlight), Realistic Bounce (gravity parabola instead
        of |sin|; same height and period, so the difference is
        subtle) and Squash on Impact.
      - 2026-12-20: Utah Teapot done (src/kinds/teapot.py, data in
        kinds/teapot_data.py from freeglut). Cairo, on its own timer:
        Newell's 32 patches tessellated once, back faces culled,
        painter-sorted. Styles Smooth (Gouraud, one cairo mesh
        pattern), Flat, Wireframe; Glossy; Detail. A view kind like
        3D Waterfall (drag/zoom/pan/Reset View). Music spins it
        faster, the lid hops on beats. tools/headless-tests/teapot.py.
        Both new kinds done.
      - 2026-12-20: "doesn't reliably react to beats, the lid doesn't
        hop often" (reported). Its beats used DVD Bounce's energy
        threshold (louder than the last second's average), run per
        frame: blind to a steady loud kick (2 beats/min on a hardcore
        track). Now BassOnsetDetector (aux_common): 30-120 Hz spectral
        flux, mean + k sd, once per chunk; measured on four real
        excerpts, see its docstring. DVD Bounce still uses the old
        one.
      - 2026-12-20: still "doesn't react to the beats … occasional lid
        jump, continuous steam; the rocking isn't related to the music".
        Measured on the live music (headless instance tapping the same
        Bluetooth sink): detection was fine at the default (113/min on a
        ~155 BPM song) but the window's Beat Sensitivity was 2.5, and
        higher meant *stricter* - 65/min, every other beat at random.
        Flipped (BassOnsetDetector.threshold_sd): higher catches more,
        2.5 -> 146/min. The rocking was a fixed 1.8 Hz sway; now each
        beat tips it to the other side through a spring. Steady steam
        lighter (22 -> 8 puffs/s) so chuffs carry the beat. With the
        user's settings: hop, rock flip and chuff 134/min together.
- [x] persist.py fails one check on main: Waterfall's hidden
      `view_hint_shown` doesn't round-trip ("all settings round-trip").
      Found 2026-12-20 while adding Boing Ball; not investigated.
      - 2026-12-20: the test's fault. It flips every bool, saving
        view_hint_shown=False; reopening a view kind then shows the
        one-time hint and sets it True, as intended. The check now
        skips that attribute.
- [x] Pipes colors should have a Main Visualizer option. Today the
      Match Main Visualizer slider blends the four band colors toward
      the main visualizer's palette (apply_effective_colors); a direct
      per-band "Main Visualizer" choice (like Peak Hold Color's) isn't
      there.
      - 2026-12-19: Pipes was removed (docs/mini-viz-gl-rewrite.md, PR
        #31), so this no longer applies.
- [ ] Mini visualizer transparency level slider - requested. This
      existed briefly as "Background Opacity" (commit 49f744b, removed
      in 7b586c6 along with Frosted/Glass Finish after a reported
      problem "especially when resizing" that couldn't be reproduced
      headlessly - window captures kept the right alpha at every
      size). Bringing it back: reuse that code (paint_background with
      alpha, window "transparency-active" class below 100%, Vector
      Scope alpha-fade trails), but first find out what broke on the
      real desktop while resizing (needs a description/recording).

- [x] **Done 2026-11-25** (menu > Main Visualizer).
      Mode with the main visualizer turned off, to run only the mini
      visualizers - requested. Likely: a toggle that pauses projectM
      (ProjectMView.set_paused) and shows a "Main visualizer off" note,
      while audio keeps reaching the mini visualizers (that path is
      separate from projectM). Note "Main Visualizer" colors/background
      would freeze while it's off.

- [x] Rewrite of the mini visualizers, or at least some of them?
      aux_window.py is ~7,000 lines with every kind in one class; a
      split into one module/class per kind (shared base for settings,
      colors, background, persistence) would make fixes like Needle
      mode and new kinds (Boing ball, teapot) much easier. Relates to
      the existing "different graphics library" and shared-FFT entries.
      - 2026-12-20: the drawing side is done (docs/mini-viz-gl-rewrite.md:
        six kinds on GL in mini_gl.py, Pipes and Terrain gone), but
        aux_window.py is still one class for every kind. The split into
        one module per kind is still open.
      - 2026-12-20: split done. Each kind's drawing and settings handlers
        are a mixin in src/kinds/ (vu, peak, oscilloscope, xy,
        vectorscope, spectrum, spectrogram, waterfall, dvd, plus shared
        meters, scopes and view3d); constants and audio helpers moved to
        aux_common.py. AuxVisualizerWindow inherits the mixins, so it's
        a pure move: all 156 methods identical (AST-compared). Per-kind
        state is still set up in AuxVisualizerWindow.__init__. How to add
        a kind: src/kinds/__init__.py.

- [x] **Done 2026-11-25** (README rewritten after ~/Projects/twine's, new
      docs/screenshots/).
      NEXT (after the now-playing branch): Updated README for GitHub with
      new screenshots and the app logo - requested ("make an updated
      README for the git including screenshots and displaying the
      logo"). The current screenshots/ (preset-1/2, menu, preferences-
      audio/playback/rendering) predate projectM and the newer UI
      (folder-tree preset browser, Playback page with Beat-Driven Cycle,
      Now Playing card). Show the scalable app icon
      (data/icons/hicolor/scalable/apps/com.cameronlp.Melange.svg) at
      the top. Screenshots can be taken from a headless mutter session
      (see the GUI-test notes) so nothing appears on the desktop, but a
      few real-desktop ones may look better - ask.

- [x] **BUG**: Drop-down menu is sometimes extremely wide - reported
      ("the drop down menu is sometimes extremely wide, fix"; it's the
      Audio Source submenu). Cause: PipeWire sink descriptions are
      "<card name> <port name>", e.g. "500 Series Chipset Family
      On-Package High Definition Audio (HD Audio) HDMI / DisplayPort 3
      Output" (97 chars), and GtkPopoverMenu sizes every page to its
      widest item, so the whole hamburger menu got that wide. "Sometimes"
      = whenever such a sink exists (HDMI outputs, docks). Fixed in
      window.py's new list_sink_labels: strips the card name
      (device.description) from the front, giving "HDMI / DisplayPort 3
      Output" / "Speaker"; keeps the full description for sinks that
      are only the device name (Bluetooth) or when two short labels
      would collide; then middle-ellipsizes anything over
      AUDIO_SOURCE_LABEL_MAX_CHARS (40). Labels checked against real
      pactl output on the dev machine; not yet checked visually in the
      Flatpak build.

- [x] Album field for Now Playing - requested ("Add Album field in now
      playing"), built. now_playing.py's _info_from_proxy now also
      reads xesam:album from Metadata (previously ignored entirely -
      only title/artist/art/status/length were read). New Show Album
      Preferences toggle, off by default (matching Show Playback
      Time's own off-by-default precedent for a newer, non-essential
      field) - a new now_playing_album_label sits between Artist and
      Playback Time, hidden whenever either the toggle is off or the
      current track simply has no album tag, same pattern as Title/
      Artist. Included in the existing width (apply_now_playing_width)
      and text style (apply_now_playing_text_style) label loops, so it
      automatically gets Text Box Width/Text Size/Font/Color/alpha
      applied the same as every other line - and since apply_now_
      playing_art_size already measures now_playing_text_box as a
      whole rather than hardcoding which labels exist, Album Art
      Size's Auto mode picks up the extra line with no changes needed
      there either.
      Verified in the sandbox: off by default with the label hidden,
      enabling it shows the real album text, an empty album tag stays
      hidden even with the toggle on, width/text-size changes apply to
      it too, and - checking the actual production data path, not
      just the window.py side - now_playing.py's real _info_from_proxy
      genuinely includes an "album" key in what it reports.
- [x] X-Y Scope and Vector Scope square by default - requested,
      clarified as meaning their actual *window* default size/aspect
      ratio ("as in their windows"), not just the drawn content inside
      whatever rectangular size the window happens to be. 400x400
      default via a kind in ("xy", "vectorscope") branch in
      aux_window.py, same style as the existing dvd/terrain-waterfall-
      pipes special cases.
      This went back and forth once this session: built, then reverted
      on an initial "the x-y scope is broken now"/"also the vector
      scope" report, then re-applied here once that report turned out
      to be unrelated - root-caused (with real evidence, not
      speculation) to two separate environment issues rather than
      anything wrong with the square size itself:
      1. This session's own `flatpak run --command=python3 ... -`
         sandbox verification scripts were leaving orphaned Flatpak
         instances running in the background instead of fully exiting
         even after app.quit() - 13 stray `com.cameronlp.Melange`
         processes had accumulated (confirmed via `flatpak ps`), any
         of which could have been showing a real window still running
         stale code from earlier in the session. Cleaned up via
         `flatpak kill com.cameronlp.Melange`; see [[melange_flatpak_
         test_orphans]] memory note for the reusable fix.
      2. A genuinely separate, follow-up report ("both seem to be
         limited by a diamond shaped area" after resizing) turned out
         to be expected, correct behavior, not a bug - confirmed via
         plain-Python math with no GTK/Flatpak involved (so it can't
         hang): Vector Scope is a goniometer (rotates L/R into Mid/
         Side), for which the reachable region for any signal bounded
         to [-1,1] on both channels is *exactly* a diamond by
         construction - the standard, correct goniometer look. X-Y
         Scope's plain L-vs-R scatter genuinely can reach all four
         corners (confirmed: 56/5000 random samples landed within 0.9
         of both axes), but doing so needs both channels independently
         near full-scale at the same instant, a low-probability joint
         event for random noise and rarer still for real, correlated
         music - so the visibly dense trace naturally reads as diamond/
         lens-shaped with sparse corners. Not present before because
         Labels (crosshair) defaulting off previously, plus the small
         window, made it easy to not notice.
- [x] X-Y Scope: adjustable "Points" setting and a "Curved Lines"
      toggle, both requested. Two new controls in its settings
      popover (aux_window.py):
      - Points (self.xy_points, slider 0-200, "All" at 0) subsamples
        the current audio chunk down to that many evenly-spaced
        indices (always including the chunk's actual first/last
        sample, not just every Nth by a fixed stride) instead of
        plotting every raw sample - previously the "number of lines"
        was just whatever the audio callback's chunk size happened to
        be, with no way to reduce it.
      - Curved Lines (self.xy_curved, on by default) draws a smooth
        Catmull-Rom-to-Bezier curve through the plotted points instead
        of a plain straight polyline, requested to look more like a
        real analog scope's continuously-curving beam trace rather
        than a jagged line between discrete samples - toggleable back
        to the original straight-line look. Implemented as 4 small
        helpers (stroke_smooth_path/_rainbow, stroke_straight_path/
        _rainbow) so both the solid and rainbow color modes get proper
        curved or straight rendering.
      Verified in the sandbox (capturing which stroke helper actually
      ran and with how many points, rather than pixel-scanning - a
      full pixel scan across several Cairo surfaces caused a genuine
      multi-hour hang earlier this session, see [[melange_flatpak_
      test_orphans]]): defaults are xy_points=0/xy_curved=True; a
      500-sample chunk with Points=50 reaches the stroke helper with
      exactly 50 points; toggling Curved Lines switches between the
      smooth and straight helpers correctly in both color modes; the
      Catmull-Rom control-point math itself checked directly (not
      just "did it crash") - control points for 4 exactly collinear
      input points land exactly on that line (y=0 for both), i.e. a
      straight input never produces a spurious curve/bow.
- [x] X-Y Scope/Vector Scope: "Equal Aspect Ratio" toggle, requested
      ("maintain equal aspect ratio... to the scopes"). Confirmed via
      real introspection first, not assumed: GTK4 genuinely has no
      window-level geometry-hint/aspect-ratio API left (Gdk.Toplevel
      and Gtk.Window both have zero aspect/geometry/hint methods -
      GTK3's old set_geometry_hints() is gone), so there's no way to
      make the compositor itself lock an actual interactive window
      resize to a fixed ratio. Implemented at the *content* level
      instead, which is achievable and was the recommended fallback:
      a new shared apply_aspect_letterbox(cr, width, height) always
      paints the real background across the full canvas, then - only
      when self.maintain_aspect_ratio is on (default) - confines
      everything drawn afterward to a centered square inscribed in
      whatever rectangle shape the window/drawing area actually is,
      by translating cr so (0,0) becomes that square's own corner;
      returns the (possibly-reduced) width/height for the rest of the
      draw function to treat as the whole canvas. Both draw_xy_scope
      and draw_vector_scope now start with this call instead of their
      own separate background paint - for Vector Scope specifically,
      this also correctly resizes its persistent vector_surface trail
      buffer to the square size, not the full rectangle. New "Equal
      Aspect Ratio" switch in both kinds' settings popovers.
      Verified in the sandbox by capturing the actual Cairo matrix
      translation and returned width/height (not pixel-scanning):
      ON, a 600x300 canvas correctly reduces to a centered 300x300
      square translated by exactly (150, 0) for both kinds; OFF
      passes 600x300 through unchanged with no translation; an
      already-square 400x400 canvas is correctly a no-op either way.
- [x] X-Y Scope/Vector Scope: "Zoom" slider, requested. New
      self.scope_zoom (0.25x-3.0x, default 1.0x) multiplies the
      existing auto-computed trace scale in both draw_xy_scope and
      draw_vector_scope, so 1.0x looks identical to before this
      setting existed - lets a quiet signal that only uses a small
      fraction of the square be zoomed in, or a hot one zoomed out to
      avoid clipping. Same shared settings-popover block as Equal
      Aspect Ratio above. Verified in the sandbox by checking the
      actual rendered pixel position of a known extreme sample
      (left=1.0, right=0.0) against the exact predicted formula at
      0.5x/1.0x zoom for both kinds (all 4 exact matches); 2.0x on a
      400px canvas legitimately pushes that same full-scale sample
      off-canvas, which is expected clipping (same as a real scope
      going off-screen at high gain), not a bug.
- [x] TODO: Vector Scope's default Dot Size should be larger -
      requested, not implemented. Currently self.vector_dot_size
      defaults to 1.2 (aux_window.py), with an existing "Dot Size"
      slider (0.5-4.0) in its settings popover already exposing this -
      just the default value needs bumping, not a new control.
      - 2026-12-20: default now 2.0. Saved windows keep their value.
- [x] TODO: Now Playing's Lock to Window Size should default on -
      requested, not implemented. self.now_playing_lock_to_window
      (window.py) currently defaults to False; the Scale row/control
      it hides when enabled already exists (see the Now Playing
      settings consolidation above) - just the default value needs
      flipping, not a new control.
      - 2026-12-20: default now on (Reset All Preferences too). A saved
        setting is kept.
- [ ] Now Playing artwork missing for sandboxed (flatpak) players -
      cause found, not fixed. Rufin (app.rufin.rufin, a flatpak) sends
      mpris:artUrl = file:///home/cameron/.var/app/app.rufin.rufin/
      cache/rufin/covers/<hash>/<hash>/512.image - a valid JPEG on the
      host, but flatpak hides other apps' ~/.var/app folders even with
      --filesystem=home:ro, so inside Melange's sandbox the file
      doesn't exist and load_contents_async fails (placeholder shown).
      GNOME's own media controls show it only because gnome-shell
      isn't sandboxed. Confirmed with one-off `flatpak run
      --filesystem=...` tests: both `~/.var/app/app.rufin.rufin/
      cache:ro` and `~/.var/app:ro` make the file readable.
      Options considered:
      - Quick fix: add `--filesystem=~/.var/app/app.rufin.rufin/
        cache:ro` to the manifest (one line, Rufin's cache only).
      - Not recommended: `~/.var/app:ro` (every flatpak app's private
        data - mail, chats, browser profiles - becomes readable, and
        Melange also has network access); `flatpak-spawn --host`
        (sandbox escape).
      - Per machine: `flatpak override --user --filesystem=~/.var/app/
        <player-id>/cache:ro com.cameronlp.Melange` (or Flatseal).
      - Opt-in online cover lookup (e.g. Cover Art Archive by artist/
        album) as a fallback for art that can't be reached at all -
        sends listening history to a third party, so off by default.
      - Upstream: ask players to send an https:// or data: artUrl.
        Also check whether Melange's loader (Gio.File) handles data:
        URIs at all.
      Update 2026-11-24: a per-player grant for Rufin was tried and
      worked, but was taken out again - no new filesystem permission for
      now. Still open; options as above (folder picker, per-machine
      flatpak override, manifest grant).
- [ ] POSSIBLE: In-app per-player artwork access via the folder picker
      portal - only worth it if Melange gets distributed (e.g.
      Flathub) or several sandboxed players are in regular use; for
      just Rufin the one-line manifest grant above does the same job.
      Idea: when art fails to load and the artUrl path is inside
      another app's ~/.var/app/<id>/<cache|data|config>/, derive that
      folder (e.g. ~/.var/app/app.rufin.rufin/cache - narrow, and
      stable unlike the per-album hash folders), show "Artwork from
      <player> isn't accessible" with an Allow Access... button that
      opens Gtk.FileDialog.select_folder() at that folder. Check the
      picked folder really contains the current art (relative path
      resolves under the returned /run/user/.../doc/... path), then
      remember host-prefix -> granted-path and rewrite art paths
      through it. If the portal route fails, the same folder detection
      can show the exact `flatpak override` command instead.
      Unverified, needs a real click-through (can't be done headless):
      1. whether the document portal will export a folder inside
         another app's ~/.var/app at all (decides if this works);
      2. whether the picker honours an initial folder Melange's own
         sandbox can't see;
      3. whether the grant persists across Melange restarts.
      Won't cover players that put art in /tmp (Melange's /tmp is
      private) or inside another sandbox's private /tmp, nor players
      that send no artUrl.
- [x] TODO: Option to hide artwork in Now Playing - requested ("option
      to hide artwork in now playing"). Note: a Show Artwork switch
      already exists in Now Playing's Preferences
      (build_now_playing_show_artwork_control, window.py) and turning
      it off hides the art frame entirely. Clarify what's wanted
      beyond that - likely candidates: hide only the placeholder icon
      when there's no real cover (e.g. "Show Placeholder" / "Hide
      artwork when unavailable", so browser tabs and players whose art
      can't be read - see the sandboxed-players entry above - show
      text only), or a quicker way to toggle it than Preferences (a
      hamburger-menu item like Now Playing itself has).
      Done 2026-11-24 as the likely intended variant: new Show
      Placeholder switch (Displayed Fields) - off hides the art frame
      when a track has no usable artwork instead of showing the generic
      icon. Show Artwork still hides artwork entirely.
- [x] TODO: Now Playing artwork should have a minimum size, equal to
      the size it would be if title/artist/album/time were displayed -
      requested, not implemented. Currently apply_now_playing_art_size's
      Auto mode measures now_playing_text_box's own real natural height
      (see the Album Art fix above) and sizes the art frame to match
      it directly, so with every text field hidden (Show Title/Artist/
      Album/Playback Time all off, e.g. only Show Artwork on) the text
      box's natural height collapses toward zero and the art frame
      shrinks along with it. Needs a floor: compute what the text box's
      height would be with those fields shown (or a fixed reference
      value) and clamp Auto sizing to never go below it, rather than
      just following the text box's actual current (possibly empty)
      height unconditionally.
      Done 2026-11-24: Auto art size never goes below the text column's
      height with all four lines showing at the current text size.
- [ ] TODO: If title/artist are unknown (e.g. a bare stream/browser tab
      with no MPRIS metadata), show the player source name and maybe
      "Unknown Artist"/"Unknown Title" instead of just hiding those
      fields - requested, not implemented. Currently
      update_now_playing_visibility (window.py) only shows the Title/
      Artist labels when both the corresponding Show */ toggle is on
      *and* info["title"]/info["artist"] is non-empty
      (now_playing.py's _info_from_proxy returns "" when
      xesam:title/xesam:artist are absent from Metadata) - so a source
      with no metadata at all currently shows nothing in those fields
      rather than any placeholder text. The player source's own display
      name is already tracked and available with no new plumbing
      needed: self.now_playing_players (populated by
      on_now_playing_players_changed from NowPlayingWatcher's
      identities dict) maps info["bus_name"] to the same human-readable
      Identity string (e.g. "Firefox") already used elsewhere for
      source selection. Not yet decided: whether the source name
      replaces the title line entirely when title is unknown, or shows
      alongside "Unknown Title"/"Unknown Artist", and whether this
      should be unconditional or its own toggle.
- [x] Labels (self.show_labels) default on for "scope, etc" mini
      visualizers - requested, implemented. Resolved the open question
      of which kinds count: X-Y Scope, Vector Scope, and Oscilloscope
      default to labels on; VU Meter/Spectrum/etc. (and everything
      else) stay off by default, since show_labels is a per-instance
      (not global) flag - each aux window kind gets its own
      AuxVisualizerWindow instance, so this doesn't force VU Meter's
      needle ticks on too. Verified in the sandbox: xy/vectorscope/
      oscilloscope show_labels=True, spectrum/vu/dvd show_labels=False.
- [x] Now Playing Enabled toggle in the hamburger menu (in addition to
      Preferences) - built. now_playing_enabled_changed became a real
      win.now-playing-enabled stateful action (was previously a plain
      Python callback wired only to a Preferences build_toggle_row
      switch) - same shape as Transparency Mode/Immersive Mode.
      Preferences > Appearance > Now Playing > Enabled is now an
      action-name-bound Adw.SwitchRow instead, so it and the new menu
      item stay in sync automatically in both directions via the
      shared action, with no extra state to reconcile. Menu item
      appended at the end of the window-management section (after
      Transparency Mode) - preserves Mirror Windows' own positional
      index (item 0) once again.
      Verified in the sandbox: the action exists, the menu item is
      present at the right position, and - properly presenting both
      the window and the Preferences dialog this time (action-name
      resolution needs a real ancestor chain to the "win" group, which
      an unpresented dialog doesn't have - a gap in this verification
      itself, not the feature, caught and corrected before concluding
      anything) - toggling either the action or the real Preferences
      switch updates the other.
- [x] Now Playing text color's alpha channel now actually applies -
      real gap found and fixed while logging it as a TODO earlier
      ("now playing text transparency"): the Text Color
      Gtk.ColorDialogButton already let picking a translucent color
      (GTK4's color dialog has an alpha slider by default), but
      apply_now_playing_text_style only ever read color.red/green/
      blue into Pango.attr_foreground_new - alpha was silently
      dropped, so picking one had zero visible effect. Added
      Pango.attr_foreground_alpha_new(int(color.alpha * 65535))
      alongside the existing foreground attribute - Pango keeps color
      and its alpha as two separate attribute types. Verified in the
      sandbox that setting a translucent color produces a foreground-
      alpha attribute with the correct value on the title label.
- [x] VU LED segments' peak-hold outline now uses the custom Peak Hold
      Color - the bug found and logged earlier this session
      (draw_vu_led's hold-segment outline still called self.
      canvas_foreground_rgba(0.9) directly, never updated when Peak
      Hold Color was added) is now actually fixed:
      cr.set_source_rgba(*self.peak_hold_draw_color(0.9)). Verified by
      rendering a real Cairo surface with a custom green color set and
      confirming that exact color genuinely appears in the pixel
      buffer, not just that the state changed.
- [x] Simplify the Now Playing settings - requested, designed and
      built. The group had grown to 19 separate controls (Enabled,
      Source, Placement, six Show */Background toggles, Album Art
      Size, Auto-Hide + its delay, Periodic Fade + its interval, Text
      Size, Font, Text Box Width, Scroll Long Titles, Text Color) -
      collapsed to 11 top-level rows, with everything still fully
      configurable:
      - Displayed Fields - the 6 Show Title/Artist/Album/Artwork/
        Playback Time/Background toggles moved into one collapsed
        Adw.ExpanderRow (first use of this widget in the codebase),
        unchanged individually.
      - Scale - one new slider (50%-200%, default 100%) replaces Text
        Size, Album Art Size, and Text Box Width. Text Size/Text Box
        Width scale off shared NOW_PLAYING_BASE_TEXT_SIZE (13px)/
        NOW_PLAYING_BASE_WIDTH (28 chars) constants via a single
        recompute_now_playing_scale() method; Album Art Size's old
        manual override is gone since its Auto sizing already measures
        the real (now-scaled) text column height, so it tracks Scale
        for free with no separate art-scaling code.
      - Lock to Window Size - new toggle; when on, Scale is hidden
        (self.now_playing_scale_row.set_visible(False)) and the
        effective scale is instead computed from the real main window
        width against a NOW_PLAYING_REFERENCE_WIDTH=800 baseline
        (matching window.ui's own default-width), clamped to the same
        50%-200% range. Required a genuinely new mechanism for this
        codebase - there was no existing window-resize hook anywhere
        (window.py/mirror_window.py/aux_window.py all confirmed clean
        via grep) - added a do_size_allocate override on MelangeWindow
        itself, since Gtk.Window's default-width/height properties are
        only the *initial* requested size in GTK4 and don't track a
        live interactive resize.
      - Auto-Hide and Periodic Fade each collapsed from a toggle row +
        a separate always-visible slider row into one Adw.ExpanderRow
        with show_enable_switch=True - the switch is the same on/off
        state as before, and flipping it also auto-expands/collapses
        the row (synced via notify::enable-expansion) so the Delay/
        Interval slider only takes up space when it's actually
        relevant, without needing a second click to see it.
      Verified in the sandbox against real MelangeWindow/widget
      instances: default values unchanged from before this change
      (scale=1.0 behaves identically to the old hardcoded defaults),
      Scale=1.5 produces the expected proportional text_size/width,
      Lock to Window Size hides the Scale row and a real
      set_default_size() + do_size_allocate() genuinely rescales text
      (clamped correctly at the 200% ceiling), disabling it restores
      the manual value, both ExpanderRows construct as real
      Adw.ExpanderRow widgets with working switch<->expansion sync,
      and Album Art's Auto sizing still exactly matches the (rescaled)
      text box's measured height.
- [x] VU Meter needle defaults to solid, not rainbow - requested
      ("vu needle should not default to rainbow"). Confirmed
      draw_vu_needle's pointer line (not the arc/zones, which are
      hardcoded regardless of color_mode the same way the bar/LED
      styles' zone colors are) does respect self.color_mode - "vu"
      simply wasn't in the kind-list that already defaults Oscilloscope/
      Vector Scope/X-Y Scope/Spectrum to solid instead of rainbow.
      Added it. Only visibly affects the needle style specifically -
      bar/LED styles never reference color_mode in their own zone-color
      logic either way, so this doesn't touch them. Verified in the
      sandbox that a freshly constructed VU Meter window now defaults
      to color_mode == "solid".
- [x] Fixed: Now Playing album art rendered too large/tall - reported
      bug ("it is scaled to full size, too large/tall. It should be
      limited by the box size"). Root cause: now_playing_art (a plain
      Gtk.Picture) had no explicit valign set, so it defaulted to
      FILL - it stretched to match now_playing_box's full allocated
      height (driven by the text column next to it) instead of
      staying at its own requested size, getting worse the taller the
      text column got (more lines shown, or a bigger Text Size).
      Fixed by setting valign/halign to CENTER, which is what actually
      makes set_size_request mean something for this widget.
      Also added the requested new setting: Album Art Size (0 = Auto,
      the default, else a fixed pixel size up to 128px). Auto
      measures now_playing_text_box's own real natural height via
      Gtk.Widget.measure() - what was requested ("in general it should
      match the height of the lines of now playing text") - rather
      than computing it from font metrics by hand, so it stays correct
      automatically across every combination of Show Title/Artist/Time
      and Text Size without needing to know how tall a line of text
      actually renders. Re-evaluated on every relevant change: field
      visibility (apply_now_playing_field_visibility), text style/size
      (apply_now_playing_text_style), the playback-time label's own
      visibility (update_now_playing_position, since that toggles
      independently on its own 1-second timer), and the new setting
      itself. now_playing_text_box (previously a bare local variable)
      is now stored as self. to make this measurement possible.
      Verified in the sandbox against a real, presented window (needed
      for measure() to give real numbers): the picture no longer
      defaults to FILL alignment, the Auto size is a real positive
      square number that actually grows when Text Size increases and
      shrinks when a text line (artist) is hidden, and an explicit
      fixed size correctly overrides Auto until switched back.
      Follow-up, the same bug persisted after the above ("the album
      art still does not change size... by default it should scale
      with the height of the text") - the CENTER-alignment fix wasn't
      actually the whole story. Real root cause, confirmed directly:
      Gtk.Picture's *natural* size comes from the loaded paintable's
      own intrinsic dimensions - measured a real 500x500 texture (the
      user's actual Firefox album art) and got natural=500 even with
      set_size_request(44, 44) on the picture itself. size_request
      only ever raises the *minimum*, never caps natural size from
      above, so with CENTER alignment (not stretching to fill) the
      box still allocated the picture close to the full 500px image
      size regardless of whatever apply_now_playing_art_size had just
      computed - the setting was changing a number nothing downstream
      actually treated as a maximum. Also confirmed Gtk.Overflow.HIDDEN
      on a wrapper does NOT fix this either (tried and measured) - it
      only clips *rendering*, the wrapper's own measure() still
      propagates the child's oversized natural size upward, which
      would still be able to distort the layout despite content
      merely looking visually clipped.
      Real fix: now_playing_art (the Gtk.Picture) lives inside a new
      now_playing_art_frame (a Gtk.ScrolledWindow with both scrollbar
      policies NEVER and propagate-natural-width/height set False) -
      confirmed by direct measurement that this specific combination
      is what actually caps *both* minimum and natural size to exactly
      what's requested on the frame, regardless of the child's own
      preferred size (it's a "fixed viewport onto content that can be
      bigger", just repurposed here for a static image instead of
      scrollable content). The inner Picture now fills whatever the
      frame gives it (FILL, not CENTER) and COVER-crops/scales the
      real image down to fit. All the existing show/hide and size
      logic (load_now_playing_art, apply_now_playing_art_size) now
      targets the frame instead of the picture directly.
      Verified this time against the real 500x500 texture end to end:
      the frame's actual measure() result (not just its requested
      size) is genuinely capped at the Auto-computed value with the
      real image loaded, the full real pipeline (real art_url -> real
      async download -> real texture -> capped display) produces a
      correctly-sized frame, and increasing Text Size grows both the
      Auto setting *and* the frame's real measured natural size
      together, confirming they're actually linked now rather than
      one being cosmetic.
- [x] Fixed: Lock Preset didn't actually stop cycling, just its
      result - reported bug ("if lock is on then cycling should be
      completely stopped from running... toast 'preset is locked'
      messages persist"). Cycling's greyed-out Preferences controls
      were only ever cosmetic - the JS-side auto-cycle setTimeout
      chain (main.js) kept ticking the entire time a preset was
      locked, relying solely on next_preset()'s own preset_locked
      check to block each attempt *after* the fact, which meant
      "Preset is locked" re-toasted on every single interval instead
      of just once. Added a real pause: main.js's scheduleCycleTick/
      setCycleInterval gained a cyclePaused flag and a new window.
      setCyclePaused(paused) that actually clears/reschedules the
      timer itself (resuming starts a fresh interval from now, not
      wherever the previous one left off - acceptable, since jitter
      already means the exact delay isn't meant to be predictable).
      lock_preset_changed now calls it alongside the existing
      cycling_group.set_sensitive() toggle. Scoped to exactly what was
      reported (the Cycling group/Cycle Interval timer) - Beat
      Detection's own cycle trigger (a separate feature, its own
      Experimental-page settings, not part of what's greyed out by
      Lock Preset) has the same underlying shape (checkBeat gates on
      its own beatCycleEnabled flag, also routes through next_preset()
      on a hit) but wasn't touched, since it wasn't part of this
      report and isn't currently disabled by locking either - worth
      a look if it turns out to have the identical spam problem.
      Verified in the sandbox against the real running app (not just
      state assertions): with a real 1-second cycle interval and Lock
      Preset on, zero "Preset is locked" toasts fired over 3.5 real
      seconds (previously would have fired ~3 times) - confirms the
      timer itself stopped ticking, not just that its result kept
      getting silently swallowed.
- [x] Disable the 3D mini visualizers (Terrain/Waterfall/Pipes) until
      their performance can be improved - requested, not implemented.
      Related to the already-logged Mini Visualizer efficiency TODO
      above (no profiling done yet for any of them) - this is a
      narrower, more immediate ask (hide/disable specifically the 3D
      ones from the menu in the meantime) rather than waiting on a
      real perf fix.
      - 2026-12-19: being handled by docs/mini-viz-gl-rewrite.md
        instead. Terrain is merged into Waterfall, Waterfall draws
        with GL (about 4% of a core, down from about 9%), and Pipes is
        due for removal.
      - 2026-12-20: done that way instead of disabling them: Terrain
        merged into Waterfall (#25), Pipes removed (#31), Waterfall on
        GL by default (#33).
- [x] FPS counter overlay for visualizers, toggleable - requested, not
      designed. "Including the mini ones" implies both the main
      window and every aux_window.py kind - unclear yet whether this
      is one shared per-window toggle or a single global setting,
      and where it would live in each window's own settings surface
      (main window has Preferences; aux windows have their own
      settings popover; mirror windows have neither an easy place for
      it, matching the earlier "these have no settings-dialog
      infrastructure" theme).
      - 2026-12-20: done as one global switch, Preferences > Visualizer
        > Rendering > Show FPS Counter (saved). Top-left corner of the
        main window and of every mini visualizer: frames each one really
        drew in the last second (projectM's renders; a mini window's GL
        or Cairo draws). Mirror windows get none: they show the main
        visualizer's frames. tools/headless-tests/fps.py.
- [x] Needle VU meter not vertically centered - reported bug
      ("the entire VU needle dial is not centered"), root-caused and
      fixed. draw_vu_needle anchored the needle's pivot a fixed 4px
      above the cell's bottom edge regardless of the gauge's actual
      radius - fine when the cell's height was the limiting dimension
      for radius (min(w/2, h)*0.92), but whenever the cell's *width*
      was the limiting dimension instead (the common case at this
      window's default aspect ratio, and any time it's resized taller
      than wide), the resulting radius was much smaller than the
      available height, leaving a large empty gap above the dial while
      it stayed pinned to the bottom. Confirmed by rendering the real
      draw_vu_meter to a Cairo surface at the default 360x220 size and
      measuring the actual drawn pixels: 116px of empty space above
      the dial vs 1px below it. Fixed by deriving the pivot's y
      position from centering the whole shape's bounding box (arc top
      to pivot dot) within the cell instead of a fixed bottom offset -
      re-measured the same way after the fix: 57px above vs 60px
      below (centered within a few px). Also re-verified at a wide/
      short aspect ratio (700x140) where the cell's height is the
      limiting dimension instead, to confirm that case - which was
      already correct - didn't regress: 1px above vs 4px below,
      basically unchanged from before.
- [x] **Done 2026-11-25:** the popover is gone - settings are now a
      sidebar inside each mini visualizer (slides in from the right,
      scrolls, closes on click-outside/Esc, no popup grabs). Original
      report kept below.
      Mini visualizer settings popover doesn't close on click-outside,
      and the gear icon itself sometimes doesn't respond - reported
      bug. This is a *known-unresolved* area, not a fresh report: a
      CAPTURE-phase click-outside fix was applied earlier this
      project's history, then a second layered fix (a notify::
      is-active-based popdown) made things actively worse ("now I
      cannot open the setting in the mini visualizers") and was fully
      reverted rather than patched further, since there was no way to
      click-test the result at the time - see that revert's own
      history for the full reasoning. The original CAPTURE-phase fix
      was left in place but explicitly "not yet confirmed as fully
      sufficient." This report confirms it isn't. "Gear icon sometimes
      doesn't respond" is a new symptom on top of that, and could
      plausibly share a root cause with the click-outside failure
      (some event/grab being swallowed or left dangling) rather than
      being two unrelated bugs - worth investigating together. Escape
      already working to close it is a useful clue: whatever's
      failing is specific to the click/pointer path, not the
      popover's dismissal logic in general.
- [x] (confirmed via reading the code, not yet fixed) VU LED segments'
      peak-hold outline doesn't use the custom Peak Hold Color -
      reported bug, root cause found: draw_vu_led's hold-segment
      outline (the "which segment the peak currently sits in" marker)
      still calls self.canvas_foreground_rgba(0.9) directly - it was
      never updated to go through peak_hold_draw_color() when Peak
      Hold Color was added this session. draw_vu_bar/draw_peak_bar/
      both Spectrum render functions all got that update; draw_vu_led
      was simply missed. Trivial one-line fix once picked up
      (cr.set_source_rgba(*self.peak_hold_draw_color(0.9))), just not
      done yet since this whole batch was requested as TODO-only.
- [ ] VU LED segments' "rainbow option does nothing" - reported.
      Real cause, found while looking at the peak-hold bug above:
      draw_vu_led's segment colors are hardcoded to the fixed green/
      yellow/red zone convention with no reference to self.color_mode
      or self.color at all - same as draw_vu_bar, which documents this
      as *deliberate* ("kept fixed - not the user color setting -
      since the zones themselves are the information"). So this may
      not be a bug in the sense of broken code so much as a design
      decision the user is now pushing back on for LED style
      specifically - needs a decision on whether LED segments should
      actually respect color_mode/rainbow (and if so, how that
      interacts with the zone-color convention the bar style
      deliberately keeps) rather than a pure code fix.
- [x] Now Playing artwork doesn't appear - resolved. Directly
      confirmed the cause via a live D-Bus query (redacting the URL
      itself, just checking its scheme): the user's actual current
      audio source (Firefox) publishes mpris:artUrl as file://, the
      known-restricted case - not a new bug, the already-decided
      sandbox limitation from earlier this session (no home-
      filesystem access). GNOME Shell's own now-playing notification
      can show the same art because Shell itself isn't sandboxed.
      Asked "what is recommended?" given the concrete real-world
      impact (most desktop players cache art as file://, not
      https://, so the practical cost of leaving this restricted is
      "album art basically never shows") - recommended granting
      --filesystem=home:ro given that, since read-only home access is
      a bounded, well-understood permission and the feature is meant
      to be genuinely useful. User agreed - added to
      com.cameronlp.Melange.json's finish-args. Verified end to end
      against the exact real, live, currently-playing track (not a
      synthetic fixture): the real local file:// artwork now actually
      loads into now_playing_art (both get_visible() and
      get_paintable() confirmed) where it previously failed closed.
- [x] Placeholder artwork when Show Artwork is on but no art is
      available for the current track - requested ("audio playing
      from a source like firefox, not a music player - there should
      be placeholder artwork there"), implemented. A source like a
      browser tab typically has no mpris:artUrl at all, so the art
      frame used to just stay empty. New now_playing_art_placeholder
      (a Gtk.Image showing "audio-x-generic-symbolic", not a raw
      IconPaintable on a Picture - Gtk.Image is what actually applies
      the current foreground/symbolic recoloring automatically, a
      Picture's generic paintable snapshot does not), layered via a
      small Gtk.Overlay over the existing real-art Gtk.Picture inside
      the same now_playing_art_frame. show_now_playing_art_placeholder()
      is now the single place all 3 "no usable art" cases go through:
      no art_url at all, a failed download, and a failed image decode
      (previously each of those 3 just hid the frame). Its pixel size
      tracks the frame's own computed size (apply_now_playing_art_size,
      ~50% of the frame's side) so it scales with the Now Playing Scale
      setting like the real artwork would.
      Found and fixed a real, previously-latent bug while testing this
      (now_playing.py): NowPlayingWatcher.__init__ called
      _discover_existing_players() synchronously, which fires
      on_change() immediately if a player is already active on the
      bus at construction time - reaching back into window.py's
      self.now_playing_watcher before that attribute's own assignment
      (`self.now_playing_watcher = NowPlayingWatcher(...)`) had
      actually completed, an AttributeError. Only reproduces when
      something is genuinely already playing at the exact moment a
      MelangeWindow is constructed, which is why dozens of earlier
      sandbox tests this session never hit it. Fixed by deferring that
      call via GLib.idle_add so it runs after construction (and the
      assignment) has finished.
      Verified in the sandbox: no art_url shows the placeholder (frame
      visible, placeholder visible); a real but unreachable art_url
      fails its async load and falls back to the same placeholder;
      Show Artwork off still hides the frame entirely, not the
      placeholder; and the crash above no longer reproduces.
- [ ] "Find a better graphics engine for spectrograms?" - open-ended
      research question, not investigated. Related to (but broader
      than) the already-logged Mini Visualizer efficiency TODO and the
      shared-FFT idea below - unclear whether this means a genuinely
      different rendering approach/library or just optimizing the
      existing Cairo one.
- [ ] TODO: different graphics library for mini viz - OpenGL, NanoVG,
      etc, instead of the current per-frame Cairo (software,
      CPU-bound) rendering every aux window uses. Directly related to
      (a more specific version of) the two entries just above - a
      genuine rendering-backend swap rather than optimizing within
      Cairo. Not investigated: GTK4 has Gtk.GLArea for a real OpenGL
      context inside a widget (would need each draw_* function's
      Cairo calls rewritten against a different API entirely, a large
      rewrite touching every aux window kind), while NanoVG has no
      existing Python/PyGObject binding used anywhere in this codebase
      - would need vetting for one that actually works well with
      PyGObject/GTK4 before it's a real option. No decision yet on
      whether this is worth the rewrite cost versus the shared-FFT/
      other optimization ideas already logged.
- [ ] Common/shared FFT for all mini visualizers - requested again,
      reinforcing the same idea already logged multiple times above
      (each aux window currently runs its own independent FFT per
      frame - real, confirmed duplicated work, not yet implemented).
- [ ] Audio not detected on launch - reported bug, not investigated.
      No details yet on reproduction (which audio source, timing,
      whether switching sources or reloading fixes it).
- [x] **Done 2026-11-25:** settings.json - every Preferences control
      (keyed by page + row title) except Audio Source, plus theme, window
      size/maximized and the Shuffle / Now Playing / queue loop+shuffle
      toggles; saved 1 s after a change, on close and on Ctrl+Q.
      Settings should persist between app launches - requested. This
      app currently has zero settings persistence beyond the current
      session, except Settings Profiles' own explicit named-snapshot
      save/load (profile_fields/save_profiles/load_profiles) - there's
      no GSettings schema or equivalent auto-persisted defaults layer
      at all. Related to (but broader than) the already-logged Export
      Settings TODO above - that one's about getting a snapshot out to
      a portable file on request; this one's about the app remembering
      its own current settings automatically across restarts with no
      user action needed, most likely via a real GSettings schema
      (data/ already has a place for one, per this project's standard
      GNOME app layout, but none exists yet) rather than reusing the
      profiles JSON file for this different job.
      **Requested again** ("make settings persistent"). Notes from a
      fresh look: data/com.cameronlp.Melange.gschema.xml does exist
      now but is an empty <schema>, so nothing is stored. Cheapest
      route: profile_fields() (window.py) already lists a key, getter
      and setter for every profile-able setting and
      apply_profile_values() already restores them - so auto-saving
      {key: getter()} for the current state (e.g. to
      ~/.config/melange/settings.json, debounced after changes and on
      close) and applying it at startup reuses all of that. A proper
      GSettings schema is the more GNOME-native option but means
      declaring every key and type in the schema. Check which
      settings aren't in profile_fields() (window state, audio source,
      Now Playing options, aux window settings) and whether they
      should be remembered too.
      **Partly done 2026-11-25:** mini visualizer (aux window) settings
      and window size are now remembered per kind
      (~/.config/melange/mini_visualizers.json, aux_window.py
      SAVED_SETTINGS). Position can't be on Wayland. Main window
      settings are still not persisted.
- [ ] Tunable X-Y Scope that can write text/draw images - requested,
      a much bigger feature idea than a simple setting. This is the
      "oscilloscope art"/vector-monitor genre (Lissajous-style X-Y
      traces shaped to spell text or draw recognizable images via
      carefully constructed waveforms) - would need real waveform-
      synthesis work, not just a rendering tweak to the existing X-Y
      Scope aux window. Not scoped or designed at all yet.
- [ ] Now Playing text transparency - requested (TODO-only, not
      implemented). Real gap found while noting this down: the
      existing Text Color Gtk.ColorDialogButton already lets picking
      a color with less than full alpha (GTK4's color dialog has an
      alpha slider by default), but apply_now_playing_text_style
      currently only reads color.red/green/blue into Pango.
      attr_foreground_new(r, g, b) - alpha is silently dropped
      entirely, so picking a translucent color from that dialog today
      already has zero visible effect. The real fix is probably just
      also inserting Pango.attr_foreground_alpha_new(int(color.alpha *
      65535)) alongside the existing foreground attribute - Pango
      keeps foreground color and its alpha as two separate attribute
      types, confirmed to exist via introspection earlier this
      session, not something requiring a new UI control at all.
- [ ] Setting to auto-scale Now Playing's text bigger in fullscreen -
      requested (TODO-only, not implemented). Would need to react to
      notify::fullscreened (already used elsewhere in window.py for
      the fullscreen button's own icon sync) and apply some multiplier
      on top of the existing Text Size setting rather than replacing
      it - e.g. a separate "Fullscreen Scale" factor, restoring the
      configured Text Size as-is on exiting fullscreen. Interacts with
      the still-open Scroll Long Titles box-sizing bug above (if the
      text gets bigger while fullscreen, whatever fixes that bug needs
      to also handle the box's fixed size changing when the scale
      factor itself changes, not just staying fixed within one scale).
- [x] Scroll Long Titles bug - reported: "the outline box changes size
      each scroll movement... the box [should] remain fixed size
      during scrolling." Fixed, using the exact Gtk.ScrolledWindow
      technique this entry had already correctly identified (both
      scrollbar policies NEVER, propagate-natural-width/height False -
      same pattern as the Now Playing album art fix) - now_playing_
      title_label is wrapped in a new now_playing_title_frame. While
      not scrolling, apply_now_playing_title_frame_width() just
      measures and applies the label's own real natural width, so
      normal display is unaffected. While scrolling,
      start_now_playing_title_scroll() measures the label once right
      after the first tick and locks the frame to that one reference
      width for the whole run - later ticks' slightly different
      natural widths (same character count, different glyphs) no
      longer reach the frame at all, so any tick that happens to
      render wider than the locked reference gets cleanly clipped by
      the frame instead of resizing the card. stop_now_playing_title_
      scroll() releases the lock and re-measures for the static title
      once scrolling ends.
      Verified in the sandbox against a real MelangeWindow: a
      non-scrolling short title's frame width exactly equals the
      label's measured natural width (wrapper is a no-op); starting a
      real scroll with a long title locks the frame to one width;
      sampling get_size_request() across 8 real ~300ms scroll ticks
      showed the label's own natural width still genuinely fluctuating
      (231-238px, confirming the underlying bug), while the frame's
      requested width stayed at exactly one value (242px) the entire
      time; stopping the scroll released the lock and re-measured
      correctly against the real static title (252px).
      The possibly-related follow-up report ("the scroll long lines
      also seems to break after resizing the box a couple times") is
      still open - not yet reproduced/investigated on its own; may
      have been this same box-jitter bug compounding after repeated
      resizes rather than a separate issue, worth re-checking now that
      this fix is in.
- [ ] Toolbar Hide Delay bug - reported (TODO-only, not investigated):
      setting Hide Delay to 0 ("Never") keeps the header bar/nav
      arrows visible as intended, but the mouse *cursor* itself still
      disappears in fullscreen regardless. Likely cause, not yet
      confirmed: cursor-hiding in fullscreen (search for
      Gdk.Cursor.new_from_name("none")/is_fullscreen() in window.py)
      is probably its own separate mechanism from schedule_toolbar_
      hide/hide_toolbar, and likely doesn't check toolbar_hide_delay
      at all - "Never" for the toolbar wouldn't currently imply
      "never" for the cursor unless that path is also gated on it.
      Partially re-checked while logging a related bug just below:
      Gdk.Cursor.new_from_name("none") only actually appears once in
      window.py, inside hide_toolbar itself (line ~2028), which is
      only ever scheduled by schedule_toolbar_hide - and that method
      already returns early without scheduling anything when
      toolbar_hide_delay <= 0. So on a fresh read, "Never" *should*
      prevent hide_toolbar from ever firing again, cursor included -
      doesn't explain the original report as stated. Not yet
      reconciled; a plausible alternate explanation is a *stale*
      already-hidden cursor from before Hide Delay was changed to
      Never, never re-shown because nothing called set_cursor(None)
      again until an actual detected mouse move (mouse_move has a
      1px MOVEMENT_THRESHOLD_PX to filter WebKit's synthetic motion
      events) - i.e. maybe not a "cursor disappears" bug at all, but
      more like "cursor doesn't reliably reappear." Needs a real
      repro to tell which it actually is.
- [ ] **BUG**: mouse cursor disappears in fullscreen while the
      Preferences dialog is open and the mouse is moved over the
      dialog itself, reported. hide_toolbar (window.py, ~line 2004)
      hides the cursor after Hide Delay elapses unless
      self.mouse_over_toolbar is True or self.menu_open is True -
      neither of those two guards has any awareness of the
      Preferences dialog (self.menu_open is only ever set from the
      hamburger menu_button's own toggle state, confirmed via grep -
      nothing sets or checks it for Adw.PreferencesDialog). So moving
      the mouse over an open Preferences dialog in fullscreen doesn't
      count as "over the toolbar" to this logic, and the normal
      fullscreen auto-hide timer just runs its course and hides the
      cursor out from under an actively-open dialog. Not yet fixed -
      likely needs hide_toolbar's guard extended to also check
      whether self.preferences_dialog is currently presented/visible,
      the same way it already checks mouse_over_toolbar/menu_open.
- [x] Scroll Long Titles - requested ("if text title is too long for
      now playing, i want setting to have it scroll across"). New
      toggle - when on and a title's length exceeds Text Box Width,
      it scrolls as a rotating marquee instead of the normal static-
      plus-ellipsize display; a title that already fits just shows
      normally regardless of the setting. Implemented as a text-based
      marquee (rotating which substring of "title + separator +
      title" is shown, one character per 300ms tick) rather than
      actual pixel-position animation - reuses Text Box Width's
      existing character-count sizing directly as the visible window
      size, avoiding any need for real Pango/pixel measurement of the
      label's rendered width. An approximation (proportional fonts
      mean a fixed character count isn't a perfectly constant pixel
      width) consistent with how this card is already sized
      everywhere else, not a new kind of imprecision.
      Re-evaluated (started/stopped/restarted as needed, without
      resetting an already-running scroll for the same title) on every
      track change, on the Scroll Long Titles toggle itself, and on
      Text Box Width changes - widening or narrowing the window can
      push a title across the "needs to scroll" threshold either way.
      Verified in the sandbox: a long title starts scrolling
      immediately with the correct first window, the window genuinely
      advances over real time (not just an incrementing counter with
      no visible effect), re-feeding the identical title mid-scroll
      doesn't reset its position, a short title shows in full with no
      scrolling, and turning the setting off immediately shows
      whatever's currently playing in full instead of a stale
      truncated window.
      Bug fix, reported ("scroll long titles does not work after the
      font size or box width are changed"): confirmed by direct
      testing that the underlying rotation (scroll offset advancing,
      label text genuinely changing every tick) kept working correctly
      regardless of font size or width changes - the actual bug was
      that GTK's own ellipsize/max-width-chars on the title label
      (meant for the *static*, non-scrolling display) was fighting the
      manually-fed scroll text: once the character-count window's real
      pixel width exceeded what was actually available (easy at a
      larger font size, or after apply_now_playing_width unconditionally
      reset max-width-chars back to a finite value on every width
      change even while a scroll was already active), ellipsize
      clipped the already-correctly-rotating text down to a near-
      static truncated string - looked completely broken even though
      the content underneath never stopped cycling. Fixed two things:
      start_now_playing_title_scroll now sets max-width-chars to -1
      (unlimited) and ellipsize to NONE for the duration of the
      scroll, restored to the normal static values in stop_now_
      playing_title_scroll; and apply_now_playing_width now skips the
      title label specifically while it's actively scrolling, instead
      of unconditionally resetting all three labels' width limits
      every time (the real fix for the width-change half of the
      report - the scroll's own visible-window size already reads
      self.now_playing_width fresh every tick regardless, so the
      label's own max-width-chars constraint has no job to do while
      scrolling is active in the first place). Verified in the
      sandbox, reproducing both exact scenarios from the report: a
      width change during an active scroll no longer clobbers the -1/
      NONE override (confirmed on the actual GtkLabel properties, not
      just state variables), a font size change likewise leaves it
      undisturbed, and in both cases the label's actual rendered
      content is the full, untruncated (no "…") expected-length window
      on the very next tick.
- [ ] POSSIBLE: Combine Lock Preset with Cycle Interval - suggested
      ("combine preset lock with cycle interval?"), not designed. Today
      they overlap but aren't the same: Cycle Interval at 0 ("Off")
      only stops the auto-cycle timer, while Lock Preset (win.lock-
      preset, lock_preset_changed) also blocks manual next/previous
      (with a "Preset is locked" toast) and beat/drop-driven changes,
      and greys out the whole Cycling group in Preferences. Options:
      fold Lock into the Cycling settings (e.g. a single "Preset
      changes: Auto every N s / Manual only / Locked" choice); make
      Cycle Interval "Off" and Lock one control and drop the separate
      menu toggle; or keep both but present them together. Decide
      whether "lock" should keep blocking manual navigation - that's
      the main behaviour that has no equivalent in the interval
      slider. PresetManager (preset_manager.py) already treats lock as
      a cycle pause, so either way it's a UI change, not a logic one.
- [x] Rendering settings for the projectM renderer - requested
      ("rendering settings for projectm"), not done. Preferences >
      Rendering's Mesh Size, Frame Rate, Render Scale and Anti-Aliasing
      only reach Butterchurn (run_js setMeshSize/setFramerate/
      setRenderScale/setAntiAliasing); projectM ignores them, and so
      does Sensitivity. Mapping for projectM: Mesh Size ->
      projectm_set_mesh_size; Frame Rate cap -> throttle
      ProjectMView.on_tick/queue_render (and projectm_set_fps so its
      timing matches); Render Scale -> render into an offscreen
      framebuffer at the scaled size and blit/scale up into the
      GLArea's (projectM renders at whatever window size it's given);
      Anti-Aliasing -> a multisampled offscreen framebuffer, or drop it
      for projectM; Sensitivity -> scale the PCM samples before
      projectm_pcm_add_* (and/or projectm_set_beat_sensitivity).
      projectM also has settings Butterchurn didn't: hard/soft cut
      durations and sensitivity (its own beat-triggered preset
      changes - Melange currently locks them off), aspect correction,
      easter egg. Part of Stage 3 in docs/projectm-exploration.md.
      Done 2026-11-24 (remove-butterchurn): Mesh Size, Framerate cap,
      Render Resolution Scale (offscreen buffer + scaled blit) and
      Sensitivity (PCM gain) drive projectM; Anti-Aliasing was dropped
      by decision; beat cuts via projectM hard cuts. Verified headless.
- [x] POSSIBLE: Move the preset browser (and maybe settings) into a
      sidebar - suggested ("maybe move presets selector and settings to
      a sidebar or something"), not designed. Today the preset browser
      is a separate 560x560 dialog (Presets/Favorites/Queue/Loaded tabs)
      and Preferences is an Adw.PreferencesDialog - both cover the
      visualizer. A sidebar (e.g. Adw.OverlaySplitView, collapsible,
      overlaying in fullscreen) would let presets be browsed while the
      visualizer keeps playing, and suits the much larger, foldered
      projectM collection. Questions: browser only or settings too;
      overlay vs. resizing the visualizer; how it coexists with
      fullscreen/immersive/transparency modes and the auto-hiding
      header bar; whether the mirror windows are affected (they mirror
      only the visualizer widget, so shouldn't be).
      Requested again ("make presets a different window or a
      sidebar?"), now also as an option: a separate, non-modal preset
      window (an Adw.ApplicationWindow like the mirror/aux windows) that
      can sit next to or on another monitor from the visualizer, instead
      of today's modal-ish dialog. Window vs. sidebar is the first
      decision; either way the browser content (Presets tree/Favorites/
      Queue/Loaded tabs from build_preset_browser_dialog) can be reused.
      Done 2026-11-24 (sidebar branch): an Adw.OverlaySplitView sidebar
      on the right with Presets (Presets tree/Favorites/Loaded/Queue
      tabs) and Settings (the five former Preferences pages, icon
      switcher with the page name below). It pushes the visualizer
      aside; windows narrower than 720sp overlay it instead. Browse
      Presets / Show Queue / Preferences open it at the right place and
      close it when already showing; picking a preset keeps it open. The
      preset and preferences dialogs are gone. Verified headless (12/12)
      with screenshots.
- [x] About dialog: credit projectM and its preset/texture collections -
      requested ("in the about page please add contributions and link
      to projectm, cream of the crop, etc"), not done. The About dialog
      (main.py, Adw.AboutDialog) only has a "Powered By" credit section
      for Butterchurn, the MilkDrop preset converter and the baron
      pack. Add: libprojectM (https://github.com/projectM-visualizer/
      projectm, LGPL-2.1), "Cream of the Crop" presets curated by
      ISOSCELES (https://github.com/projectM-visualizer/presets-cream-
      of-the-crop, plus a note that MilkDrop presets belong to their
      authors - see its LICENSE.md), the MilkDrop texture pack
      (https://github.com/projectM-visualizer/presets-milkdrop-texture-
      pack), and the original MilkDrop (Ryan Geiss). Possibly via
      add_acknowledgement_section / add_legal_section (for the LGPL
      notice) rather than only Powered By. Also check the Butterchurn
      core preset pack (butterchurn-presets) is credited, and update
      the README's credits to match.
      Done 2026-11-24: About now credits projectM, Cream of the Crop
      (ISOSCELES), the texture pack and MilkDrop, with an LGPL-2.1 legal
      section for libprojectM and a note on preset authorship; README
      credits updated.
- [x] Now Playing window size settings - requested ("now playing window
      size settings"), not implemented; exact intent to clarify. What
      exists now: the card's size comes from the Scale slider (text
      size x box width, NOW_PLAYING_BASE_WIDTH 28 chars) or, with Lock
      to Window Size on (now_playing_lock_to_window), from the main
      window's width relative to NOW_PLAYING_REFERENCE_WIDTH (800px);
      Album Art sizing follows the text column. Possible meanings: an
      explicit width/height (or max width) for the card independent of
      text size, separate width and height controls, or settings for
      how it scales with the window size (e.g. a percentage of the
      window). Probably best designed together with the font size
      entry below, since both currently hang off the single Scale.
      Done 2026-11-24 with the font size entry: Max Width (on top of
      Scale) sets how wide the card's text can get.
- [x] Figure out Transparency Mode's "Fade Speed" - reported ("seems to
      do nothing"), not investigated beyond reading the code. What it
      does today (window.py build_transparency_fade_control /
      animate_opacity): it's the *duration* (0-2 s, default 0 =
      "Instant") of the opacity animation when Transparency Mode is
      switched on or off - nothing else. It has no effect while the mode
      stays on, and the Opacity Level slider deliberately applies
      instantly (transparency_opacity_changed cancels any fade). So
      likely causes: (1) the name/placement suggests an ongoing effect
      but it only affects the on/off toggle; (2) it defaults to Instant,
      so it only shows if set above 0 *and then* the mode is toggled.
      To check: toggle the mode with e.g. 1.5 s set and confirm the
      fade actually animates (rule out a real bug). Then decide: rename
      to "Toggle Fade Duration" (or similar) with a clearer description,
      let it also smooth Opacity Level changes, or remove it.
      Resolved 2026-11-24: Fade Speed was made for the original Hover
      Transparency (fade when the mouse enters/leaves); commit 3ab6ba8
      turned that into an always-on mode and dropped the hover part,
      leaving Fade Speed only on the on/off toggle. Restored as an
      optional "Opaque on Hover" switch (Transparency Mode group, off by
      default): with it on, the content fades to fully opaque while the
      pointer is over the visualizer and back to Opacity Level when it
      leaves, using Fade Speed. Verified headless (9/9).
- [x] POSSIBLE: Combine the "Add to Queue" and "Add to Playlist…" row
      buttons - suggested ("combine the add to queue and add to playlist
      buttons?"), not done. Each preset row (preset_row_setup/
      bind_preset_row, window.py - flat lists and the folder tree) has
      separate queue (list-add) and playlist (bookmark-new) buttons
      next to the favorite star. The playlist button already opens a
      popover (open_add_to_playlist_popover) that can include an "Add
      to Queue" entry at the top (include_queue=True) above the
      playlists and "New Playlist…". Likely: one "Add to…" button
      opening that popover with Queue first, freeing row space (useful
      in the narrower sidebar). Trade-off: queueing goes from one click
      to two - decide whether that's acceptable, or keep a quicker way
      (e.g. middle-click / a shortcut on the selected row).
      Done 2026-11-24 (sidebar branch): one "+" Add to… button per
      preset row opens the menu with Add to Queue first, then the
      playlists and New Playlist…. Queueing is now two clicks.
- [ ] BUG: mini visualizer settings popovers don't close when clicking
      outside them - reported ("have to use Esc every time"), not
      investigated. Odd, because aux_window.py already has two
      mechanisms: Gtk.Popover's default autohide, plus a CAPTURE-phase
      Gtk.GestureClick on the whole window (on_window_pressed) meant to
      popdown() on any press elsewhere. Things to check: whether
      autohide got turned off or a nested popup (the Gtk.DropDown /
      Gtk.ColorDialogButton popups inside the settings box) leaves the
      popover unable to dismiss; whether clicks on the drawing area are
      claimed by its drag gesture before the window-level gesture sees
      them; and clicks in *other* windows (the main window) - a
      popover's autohide only covers its own window. Test on a real
      desktop.
- [ ] BUG: with Opaque on Hover on, dragging the window makes it go
      transparent while dragging - reported, not fixed. Likely cause
      (unconfirmed): the click-and-drag-anywhere gesture hands the move
      to the compositor (begin_move), which grabs the pointer - GTK
      then reports a "leave" on the visualizer's motion controller
      (on_visualizer_pointer_leave, window.py), so it fades to Opacity
      Level mid-drag. Possible fixes: ignore leave events caused by a
      grab (the crossing event's mode via controller.get_current_event()
      - Gdk.CrossingMode.GRAB/UNGRAB), or set a flag when a window drag
      starts and ignore leaves until the pointer comes back. Needs a
      real-desktop check - window dragging can't be reproduced headless.
- [ ] Option to mute the "Beat detected - next preset" message -
      requested ("I want a mute for the beat detected message"), not
      done. on_projectm_beat (window.py) shows that toast on every beat
      cut, which with Beat-Driven Cycle on can be every few seconds.
      Likely: a "Show Beat Notifications" switch in the Beat-Driven
      Cycle group (Preferences > Playback), on by default to keep
      today's behaviour, plus its key in profile_fields.
- [x] BUG: Now Playing title keeps scrolling after Scale is changed even
      though the full title fits - reported ("now playing title scrolls
      if scale is changed and there is still space for full text"), not
      investigated. Likely causes from the code (unconfirmed):
      (1) update_now_playing_title only decides scroll vs. static when
      the title changes - recompute_now_playing_scale (Scale slider /
      Lock to Window Size) recomputes now_playing_width but never
      re-runs that decision, so a title that started scrolling keeps
      scrolling at a larger scale; (2) the decision is
      len(title) > now_playing_width, a character count against a
      width in "chars", not the label's real pixel width, so with a
      proportional font a title can be judged too long when it
      actually fits (or the reverse). Fix probably: re-evaluate in
      recompute_now_playing_scale, and decide from the measured label
      width vs. the available width (the scroll code already measures
      the label - see start_now_playing_title_scroll).
      Fixed 2026-11-24 (now-playing branch): scroll vs. static is
      decided from the title's real rendered width against the card's
      allowed width (now_playing_title_fits) instead of a character
      count, and is re-decided whenever Scale, Lock to Window Size, Text
      Size, Max Width or Font change (refresh_now_playing_title),
      restarting a running ticker at the new size. Verified headless.
- [x] Scrolling Now Playing text - requested ("scrolling now playing
      text"), intent to clarify. Today only the title scrolls (Scroll
      Long Titles, start_now_playing_title_scroll: a 300ms character
      ticker with a "   •   " separator); artist/album are
      ellipsized. Possibly wanted: artist/album scrolling too, smoother
      (pixel-based rather than per-character) scrolling, speed/pause
      settings, or scrolling only on hover - ask. Related to the bug
      entry above.
      Done 2026-11-24: the artist and album lines now scroll too when
      too long (setting renamed Scroll Long Text), using the same real-
      width fit test as the title; each scrolling line's width is fixed
      to the widest stretch it will show so the card doesn't change
      width while ticking.
- [x] Now Playing font size - requested ("now playing font size"), not
      implemented. Current state: there's no size control of its own.
      The Scale slider (build_now_playing_scale_control,
      recompute_now_playing_scale) multiplies text size
      (NOW_PLAYING_BASE_TEXT_SIZE, 13) and box width together - it
      replaced the old separate Text Size / Text Box Width sliders -
      and the Font button (build_now_playing_font_control) is a
      Gtk.FontDialogButton at FACE level, so it picks family/style but
      not size. Likely wanted: a text size (or "Text Size" multiplier)
      independent of Scale, or letting the Font button's chosen size
      apply. Check how it should interact with Lock to Window Size
      (which also derives text size) and Album Art's Auto sizing
      (follows the text column height).
      Done 2026-11-24: new Text Size and Max Width sliders (percentages
      on top of Scale / Lock to Window Size). Note: max width is
      measured in characters of the current font, so a bigger Text Size
      widens the card proportionally; Max Width changes how many
      characters fit.
- [x] Periodic Fade with a hidden period and a shown period - requested
      ("make fade interval have period of time before appearing and
      period of time it is shown between fades"), not implemented.
      Today restart_now_playing_periodic_fade (window.py) fades the
      Now Playing card continuously on a cosine wave over one Fade
      Interval (1-15s), so it's never fully hidden or fully shown for
      any length of time. Wanted instead: a cycle of hidden for N
      seconds -> fade in -> fully shown for M seconds -> fade out ->
      repeat, i.e. Periodic Fade's single Fade Interval slider becomes
      e.g. "Hidden For", "Shown For" (and probably a fade duration, or
      reuse a fixed short one). Ties in with item (1) of the next
      entry (much longer periods, e.g. once a minute) - both are
      really about this same timing model.
      Done 2026-11-24: Periodic Fade is now a cycle of Hidden For (0-5
      min) -> fade in -> Shown For (1 s-5 min) -> fade out, with a Fade
      Duration slider; it starts hidden, and only ticks during fades.
      Also covers item (1) of the next entry (much longer periods).
- [ ] Now Playing display follow-ups, both requested (TODO-only, not
      implemented):
      (1) Widen the Fade Interval (Periodic Fade) slider's range -
      currently 1-15s - to support much longer periods, e.g. once a
      minute or every 2 minutes. Simple range change
      (build_now_playing_periodic_fade_seconds_control's
      build_slider_row bounds) once actually done.
      (2) A new "hide until a new song plays, then show for some
      period" mode - explicitly distinct from the existing Auto-Hide
      (built last session) in two ways worth getting right when this
      is designed: Auto-Hide's "change" key includes play/pause status,
      so pausing/resuming the *same* track already re-triggers a show -
      this new mode should presumably react only to an actual track
      change (title/artist), not play/pause. Auto-Hide also shows
      immediately the moment any MPRIS info first arrives (e.g. on app
      startup with something already playing) since its "last change"
      key starts as None, which differs from anything real - this new
      mode's framing ("hide *until* a new song plays") suggests it
      should probably stay hidden through that first/already-playing
      track too, only peeking on the *next* genuine change. Needs a
      decision on whether this becomes a variant of Auto-Hide (e.g. an
      "ignore play/pause" sub-option) or a genuinely separate third
      mode alongside it and Periodic Fade.
      Additional detail supplied afterward: the *show* transition for
      this new mode should itself fade in, not snap to visible - a
      real difference from Auto-Hide's existing behavior, which
      deliberately snaps in instantly on a change (see that feature's
      own comment: "a track changing is exactly the moment you want to
      see it, not fade into view") and only fades on the way *out*.
      This new mode wants both directions to fade. Reinforces treating
      it as a genuinely separate mode rather than an Auto-Hide
      variant, since it disagrees with Auto-Hide's own show behavior,
      not just its trigger condition.
- [ ] While fullscreen, disable Transparency Mode if it's on, and
      re-enable it on exiting fullscreen - requested (TODO-only, not
      implemented). Would need to distinguish "off because fullscreen
      forced it off" from "the user explicitly turned it off while
      fullscreen" (so exiting fullscreen doesn't turn it back on if
      they didn't want it in the first place) - probably a separate
      remembered "was enabled before fullscreen" flag rather than
      reusing self.transparency_mode_enabled directly for both jobs.
      Hooks into notify::fullscreened, same signal mirror_window.py's
      own fullscreen-icon-sync already uses.
- [ ] Transparency for the mini visualizer windows - requested (TODO-
      only, not implemented). Would follow the same pattern as the
      primary window (fade a content widget, add a CSS class for the
      window's own background - aux_window.py's windows already share
      the extend_content_to_top_edge/floating-header structure) and
      probably the same "keep it simple, no sliders" shape Mirror
      Windows got (a settings-popover toggle rather than the primary's
      full Opacity Level/Fade Speed pair - aux windows do have a real
      settings popover already, unlike mirrors, so sliders are more
      feasible here if wanted).
- [ ] Visualizer creator - requested to be recorded, not designed or
      scoped at all yet. Unclear what this actually means without
      more input: a UI for building a new mini-visualizer kind (aux_
      window.py-style, Cairo-drawn) without hand-writing Python? A
      MilkDrop/Butterchurn preset editor (equations/shaders) for the
      main visualizer? Something else entirely? Needs real scoping
      before any design work starts.
- [x] Two menu reorganizations, both requested together ("I think
      there should be a transparency toggle on the main window too,
      in the hamburger. Transparency should be in the hambrrger on the
      mirrors too", following on from "should some of the mirror
      window top bar icons be moved into hamburger menus?"):
      (1) Transparency Mode is back in the main window's hamburger
      menu (window-management section, after Immersive Mode) -
      reverses the earlier "should only be in settings" decision on
      request. Preferences > Appearance > Transparency Mode still
      exists too, for the Opacity Level/Fade Speed sliders a menu
      checkbox can't hold - this is just a quick on/off alongside it.
      (2) Mirror windows get a real hamburger menu for the first time
      (previously just direct header buttons, no menu at all) - Match
      Main Window Size and Find Main Window moved into it (one-off/
      infrequent actions, following the recommendation given when
      asked), and Transparency Mode moved into it too rather than
      staying the direct toggle button it was built as a message ago
      (explicit request this time, overriding that earlier
      recommendation to keep it direct). Fullscreen stays a direct
      header button - the one thing left that's genuinely toggle-
      style/quick-access, matching the primary window's own header
      keeping Fullscreen after everything else moved into its menu.
      Needed two new real Gio.SimpleActions (win.match-primary-size,
      win.find-main-window) on MirrorWindow, since menu items can only
      invoke actions, not the arbitrary clicked-signal callbacks the
      old direct buttons used - match_primary_size_clicked's signature
      changed from (self, button) to (self, action, param) accordingly
      (its body never used that first argument either way). Also
      stored the new menu button as self.menu_button (previously a
      bare local variable) to match the primary window's own
      convention and make it reachable for inspection/testing.
      Verified in the sandbox with a real primary + real mirror
      window: the primary's menu section is exactly [Mirror Windows,
      Mini Visualizers, Immersive Mode, Transparency Mode] with Mirror
      Windows' own positional index still resolving correctly
      (appending, not inserting, avoided yet another index bump - see
      that comment's ongoing history); the mirror's own menu is
      exactly [Match Main Window Size, Find Main Window, Transparency
      Mode]; Fullscreen remains a direct action-bound button; and all
      three mirror menu actions actually run when activated (Find Main
      Window confirmed to genuinely call primary.bring_to_attention()).
- [x] Transparency Mode on Mirror Windows - asked first ("can it be
      applied to mirrors? should it?"), answered with a recommendation
      (technically easy - mirror_window.py already uses the identical
      floating-header/extend_content_to_top_edge structure - but
      probably shouldn't be synced with the primary's own setting,
      since a mirror is often projected to a second monitor/TV for an
      audience, where fading it to reveal the desktop defeats the
      point most of the time; a real per-mirror opt-in toggle would
      make sense instead), then built on "yes, build it". Each
      MirrorWindow now has its own completely independent win.
      transparency-mode action/state - toggling the primary's
      Transparency Mode has no effect on any open mirror and vice
      versa. Deliberately simpler than the primary's version: a fixed
      50% opacity and a fixed 300ms fade (TRANSPARENCY_OPACITY/
      OPACITY_FADE_MS constants) rather than the primary's
      configurable Opacity Level/Fade Speed sliders, and a single
      Gtk.ToggleButton in the mirror's own header (view-conceal-
      symbolic, next to the existing fullscreen/find-primary buttons)
      rather than a settings popover - this window has no Preferences-
      dialog-style infrastructure to put sliders in, and a plain
      on/off toggle is what was actually asked for. Reuses the exact
      same mechanism as the primary (fade a content widget's own
      opacity - self.picture here, the mirror's equivalent of
      toast_overlay - plus the same .transparency-active CSS class for
      the window's own background, already a generic class-based rule
      in style.css so no CSS changes were needed beyond a comment).
      Verified in the sandbox with a real primary + real mirror
      window pair: the mirror has its own action independent of the
      primary's (toggling one doesn't affect the other), enabling
      fades self.picture toward 50% over the real ~300ms window (not
      just state assertions - sampled actual mid-fade opacity), and
      disabling fades back to fully opaque.
- [x] Three small naming/organization requests, all done together:
      (1) "move the beat detection to an experimental section" - Beat
      Detection is now its own Preferences page ("Experimental",
      applications-science-symbolic - confirmed present in the icon
      theme before using it, unlike the earlier Appearance-icon bug)
      instead of a group folded into Playback, dropping the
      description's own "Experimental -" prefix since the page itself
      now says that. Also gives a real home for any future feature
      that needs the same framing, rather than each one bolting its
      own "Experimental" description onto whatever page it happens to
      land in. (2) "is there a better name for 'visualizer windows'?"
      - asked as a genuine question, not a command; picked "Mini
      Visualizers" (matches how these have been described in
      conversation and TODO history all session - "miniviz", "the
      miniature widgets" - and reads as clearly distinct from "Mirror
      Windows", the other windows-related menu entry) and applied it,
      rather than just answering without acting, since renaming a menu
      label is trivial to redo if it's not the right call. (3) "rename
      'browser presets' to presets" - the "_Browse Presets…" menu item
      is now "_Presets…"; also renamed the header bar's magnifying-
      glass button tooltip from "Browse Presets" to "Presets" for
      consistency, since it opens the same dialog via the same
      win.browse-presets action (not explicitly requested, but the
      same rename left half-applied would have been inconsistent).
      Verified in the sandbox: the Experimental page's icon exists in
      the real icon theme, and the hamburger menu's actual labels are
      "_Presets…" and "Mini Visualizers".
      Follow-up ("do mirror windows belong in that menu?" -> "yes,
      split it" -> "more generally, do mirror windows belong there or
      in settings?"): split the hamburger menu's shared section in two
      - Presets…/Lock Preset/Shuffle Presets (preset *behavior*) stay
      together, Mirror Windows/Mini Visualizers (opening/managing
      secondary *windows*) got their own section below a divider,
      since they'd been sitting in one undifferentiated flat block.
      On menu vs. Preferences: Mirror Windows belongs in the menu, not
      Preferences - it's an action (create a window, and a live list
      of currently-open ones that changes at runtime), not a
      configurable preference the way Transparency Mode/Now Playing
      are (ongoing state with sub-settings like opacity/placement,
      which is exactly why those moved TO Preferences-only earlier
      this session). A Preferences dialog isn't really built for
      "create a new window" actions or a dynamically-changing open-
      window list in the first place. Fixed rebuild_mirror_windows_menu's
      positional section index again (now section 3, not 2, since a
      new section was inserted before it) - this keeps happening, see
      the comment there, now spelling out the full history (four
      breaks so far). Verified in the sandbox via direct GMenu
      introspection: section 2 is exactly [_Presets…, Lock Preset,
      Shuffle Presets], section 3 is exactly [Mirror Windows, Mini
      Visualizers], and open_mirrors_section still resolves correctly
      through the new index.
- [ ] Export Settings for backup - requested, not yet designed.
      Settings Profiles (build_profiles_page/profile_fields/
      save_profiles) already save named snapshots of every slider/
      toggle covered by profile_fields, but only to this app's own
      internal profiles file (load_profiles/save_profiles) - there's
      no way to get a profile (or the current live settings) out to a
      user-chosen file the way Load Preset uses a real Gtk.FileDialog.
      A real "export" would likely reuse profile_fields' existing
      (key, getter, setter) list to serialize to JSON and a
      Gtk.FileDialog.save() to pick a destination, with an "import"/
      Load Settings counterpart handling the reverse - neither
      attempted here.
- [ ] Export Playlist for loading later - requested, not yet designed.
      Same shape of gap as Export Settings: Playlists already save/
      load internally (save_playlists, build_playlists_dialog,
      save_playlist_clicked) but only to this app's own internal
      playlists file, with no way to get one out to a portable file a
      user could back up, move to another machine, or share. Would
      need a real Gtk.FileDialog.save()/open() pair (same pattern
      Load Preset already uses) serializing one playlist's preset-name
      list to JSON, plus a decision on what happens if an imported
      playlist references presets this install doesn't have (bundled
      pack differences, or a preset that was only ever a locally-
      loaded file elsewhere) - not attempted here.
- [x] **Done 2026-12-01 (branch `perf/miniviz-cpu`):** Mini Visualizer
      efficiency - originally reported just about Spectrogram ("make
      spectrogram more efficient, it causes lag"), broadened on request
      to the mini visualizers generally ("make the miniviz graphics
      more efficient, they cause lag"). Profiled first with the new
      `tools/headless-tests/perf.py` headless harness (per-kind
      push/draw/tick costs, suspect settings variants, Match mode with
      palette updates, cProfile attribution) - baseline, findings and
      the prioritized fix list live in
      `docs/mini-viz-cpu-efficiency.md`. The confirmed "when" it burns
      CPU: rainbow modes' one-stroke-per-point drawing (worst:
      Oscilloscope Rainbow + 2048-pt Time Base, 15.6-19.8 ms/frame ≈
      59% of a core), Match + a fast Color Sampling Rate re-rendering
      the whole 3D surface on every palette update (Waterfall at the
      0.05 s setting ≈ 38% of a core), and window.py's shared FFT
      computed per chunk (~9% of a core) whenever *any* aux window is
      open even when nothing uses it. Fixes, all measured before/after
      in the doc: run-merged rainbow strokes (Oscilloscope 15.6 →
      6.4 ms, X-Y/Vector/Spectrum rainbow ~2x), colors-once-per-frame
      for Spectrum LED, the shared FFT gated to spectral windows with
      neutral gain, Match palette updates throttled to the 3D row
      cadence instead of forcing immediate re-renders, a no-op gate
      for static-scene palette updates, and push_audio reusing the
      forwarder's mono mix (no per-window re-mix or FFT_SIZE list
      copy; per-chunk bookkeeping 15x cheaper). Verified with the new
      `tools/headless-tests/drawfuzz.py` (51/51: every kind at extreme
      settings through the new code paths) and a full re-profile;
      headless `auxfuzz.py` could not run - see the new TODO below.
- [x] **Done 2026-12-13 (branch `perf/app-efficiency`):** App
      efficiency, second pass - the main window, audio path, color
      sampling, the 3D kinds, the FFT and memory. Review, baseline and
      plan in `docs/app-efficiency-plan.md`; measured with an
      old-vs-new A/B of `perf.py` in one session (unchanged code
      within +-3%). Fixes: pactl subscribe filter no longer matches
      sink-input events (every volume/track/stream change in any app
      ran 2-3 blocking pactl calls on the main thread) and its query
      now runs on a worker thread; main visualizer Framerate defaults
      to 60 instead of Uncapped; the main frame is only sampled for
      colors (GPU blit + blocking glReadPixels + palette math) while
      something uses them; the pause snapshot is freed on unpause;
      FFT in C via libgstfft/ctypes (1.4 -> 0.26 ms, same output);
      Waterfall outlines non-antialiased + inline projection + surface
      reuse (11.4 -> 4.7 ms per row); Terrain inline projection +
      surface reuse (7.1 -> 4.0 ms); Spectrum 3.0 -> 1.8 ms;
      Spectrogram column 1.6 -> 0.44 ms; Mirror Reflection renders
      once; the preset browser builds tree nodes on expand (9,984 ->
      10 at startup, ~30k fewer Python objects, RSS ~-10 MB).
      Verified: new `efficiency.py` (21/21), drawfuzz 51/51, leaks
      9/9, np_follows 12/12, old-vs-new pixel comparison (Terrain,
      untextured Waterfall and Mirror Reflection pixel-identical).
      Not done: silence gate (behavior change, needs a decision),
      compact zip index (~3-4 MB, not worth replacing stdlib code).
- [x] colors.py and bg.py are stale too: colors.py drives
      `settings_split` (hangs like auxfuzz.py), bg.py expects 3
      background choices and the old default (there are 6 now,
      default System Theme). Found during the app-efficiency pass.
      Rewritten for the dialog 2026-12-14 (19/19 each).
- [x] `pactl subscribe` outlives Melange when Melange is killed (the
      sandbox stays up holding it); headless test runs left several
      behind. Fixed 2026-12-14: the child is spawned with
      PR_SET_PDEATHSIG(SIGTERM); efficiency.py checks it dies after a
      SIGKILL (and fails without the fix).
- [x] auxfuzz.py (and toggle.py's settings-button checks) are stale
      against the current settings UI - they drive the old settings
      *sidebar* API (`settings_split`, `settings_button.set_active`,
      both removed by the settings-dialog migration in 723c0c4) and
      auxfuzz dies silently on its first kind: its excepthook appends
      the exception to a list but the killed timeout callback chain
      means the final dump never prints, so it presents as a hang
      ("START vu" forever). Discovered while verifying the mini-viz
      perf work; drawfuzz.py covers the draw paths until this is
      rewritten for the dialog UI (settings_button is now a plain
      Gtk.Button whose click opens an Adw.Dialog).
      Rewritten for the dialog 2026-12-14: auxfuzz.py drives every
      dialog control (202, 0 errors); toggle.py and sw.py replaced by
      settings_dialog.py (14/14).
- [x] Settings dialog attached/floating switch on resize: it closed and
      reopened in one go, and a floating dialog was still mid-close
      when the new page replaced settings_rows - segfault. It also
      decided from get_width(), which still holds the old size when
      notify::default-width fires, so it lagged a resize behind.
      Fixed 2026-12-14: reopen on idle after `closed`, decide from the
      default size (settings_dialog.py fails on the old code).
- [x] Mirror windows froze while the main window was minimized or
      covered: GNOME stops a hidden window's frame clock, GTK then never
      re-renders its GLArea, and mirrors show it via WidgetPaintable.
      Fixed 2026-12-14: when the main view's clock stalls (no tick for
      100 ms), mirrors show frames it renders on their clock into
      textures (ProjectMView.render_detached), at the main view's size;
      back to the live view when it's visible. mirror_hidden.py.
      (Hiding the main window with no mirror open already stops all
      rendering: 60 -> 0 fps, nothing to do there.)
- [x] "AttributeError: 'MirrorWindow' (or 'AuxVisualizerWindow')
      object has no attribute 'mouse_over_toolbar'" in hide_toolbar,
      a few seconds after closing a mirror or mini visualizer. Closing
      clears the window's __dict__ (destroy_and_dispose), and a
      hide_timer could outlive it: toolbar_leave replaced a running
      timer without removing it, so on_close_request only cancelled
      the newest, and destroy() unmapping the window sent the header
      bar a "leave" that armed a new one after the cancel.
      Fixed 2026-12-14: toolbar_leave removes the old timer first, and
      destroy_and_dispose cancels every still-pending *_timer just
      before the clear. close_timers.py (9/9; old build 2/9).
- [ ] System froze with Melange open and the screen locked
      (2026-12-14, mirror + mini visualizer open): fans up, GNOME Shell
      stopped answering D-Bus from ~10 min in (dconf, portal and
      lock-screen calls all timed out), needed a reboot. No OOM kill or
      memory pressure in the journal, and Melange was still running.
      Not yet tied to Melange. The new mirror detached rendering is the
      first suspect (a lock hides every window), but its buffers are
      capped at 4 and the audio backlog is bounded.
      Retest 2026-12-14 (build with the close_timers fix), logging
      Melange and gnome-shell CPU/RSS/GPU memory every 10 s: locked
      13:21-13:39 with Melange open, no freeze. Melange RSS 213 ->
      215 MB, GPU memory 306 -> 267 MB, CPU avg 16% (max 58%); no
      D-Bus timeouts or tracebacks. Not conclusive: unknown whether a
      mirror and mini visualizer were open, and the machine suspended
      partway through (resumed 13:38). Next: mirror + mini visualizer
      open, audio playing, plugged in so it stays awake, locked 20-30
      min.
- [ ] Crash inside libadwaita (adw_breakpoint_transition under
      adw_dialog_host_size_allocate): close a mini visualizer's
      settings dialog, reopen and close it again within milliseconds
      (first close animation still running), then shrink the window
      to 120x80. Reproduces with Melange's own breakpoints removed, and
      on 8c7ad34 (pre-existing). Repro: tools/headless-tests/
      dialog_close_race.py (~2 of 3 runs). Needs a symbolized
      libadwaita (org.gnome.Platform.Debug) to see what it touches;
      maybe report upstream. auxfuzz.py paces its close/reopen to avoid it.
- [x] Peak Hold Color - requested ("customize peak hold color too").
      New shared setting (peak_hold_color_custom/peak_hold_color,
      alongside the existing shared peak_hold_seconds/
      peak_hold_fall_rate) for VU Meter/Peak Meter/Spectrum's hold
      marker line, off by default (follows the theme-reactive
      canvas_foreground_rgba, unchanged from before) with a switch +
      Gtk.ColorDialogButton in the settings popover to opt into a
      fixed color instead. Verified by actually rendering a Spectrum
      surface to a real Cairo ImageSurface with a custom color set and
      scanning the pixel buffer for it - the picked color genuinely
      appears in the output, not just stored in state.
- [x] Spectrum defaults to Solid color - requested ("spectrum miniviz
      should be solid color default"). Added "spectrum" to the same
      kind-list that already defaulted Oscilloscope/Vector Scope/X-Y
      Scope to solid instead of rainbow.
- [x] Spectrum Height Scale - requested ("also height scaling for
      spectrum"). New settings-popover slider (0.25-2.5x, default
      1.0) multiplying the effective bar/curve height in both
      render_spectrum_bars and render_spectrum_smooth (and their
      peak-hold markers, so a hold cap stays visually attached to the
      bar it's capping) - a gain-style control, not a 0-100%-of-canvas
      one, so values above 1.0 let bars/the curve clip at the canvas
      edge rather than being capped at "fits the available height".
      Verified by rendering to a real Cairo surface at three different
      scales and confirming the drawn-pixel count actually changes
      (not just that the state variable changed).
- [x] Simplified the hamburger menu's preset entries - requested ("I
      do not want presets submenu. Just open the presets window, and
      stuff is divided by tabs. simpler") plus a related request
      ("Load preset should be in the preset tab"). Collapsed the old
      Presets submenu (Browse Presets…/Favorites…/Queue…/Playlists…)
      down to a single "Browse Presets…" item, and moved the separate
      top-level "Load Preset…" item into a button at the top of the
      Presets tab itself (build_presets_tab), above the search entry.
      win.show-favorites/-queue/-playlists still exist as actions (the
      Queue tab's own Playlists… button still uses win.show-playlists)
      - only their menu entries are gone, since every tab is reachable
      from the one dialog now anyway. Fixed rebuild_mirror_windows_menu's
      positional menu index again (5 -> 4 -> 3, this menu section keeps
      changing shape - see the comment there, which now spells out the
      full history). Verified in the sandbox: window construction
      succeeds (index resolves), the menu section is exactly
      [Browse Presets…, Lock Preset, Shuffle Presets, Mirror Windows,
      Visualizer Windows], win.load-preset still works as an action,
      and the Load Preset button is the Presets tab's first child.
      Follow-up, requested ("move the load preset button to a better
      spot? maybe the bottom?"): moved from above the search entry
      (prepend) to below the list (append) - out of the way of the
      tab's main job (browsing/searching) instead of competing with it
      for top-of-tab attention.
- [x] Reference for a possible Butterchurn -> MilkDrop transition,
      requested to be recorded ("record this as a possible exam[ple]
      to look at"): https://silkdrop.vercel.app/ - not yet looked into
      (what it actually is, how it renders, license, whether it's
      still a WebGL/JS engine like Butterchurn or something closer to
      native MilkDrop) or evaluated against this codebase. Purely a
      pointer for later, nothing investigated or decided.
      Obsolete 2026-11-24: Melange now renders with projectM;
      Butterchurn was removed.
- [x] Real bug found and fixed while investigating "why does it not
      load '.../deepseek_json_20260904_de78cf.json'": that specific
      file is syntactically valid JSON but not a real Butterchurn
      preset - an AI-generated (DeepSeek) file with an invented schema
      (presetName/shapes/waves/motionVectors/beatDetection/variables/
      effects, perFrame as an array of JS-looking expression strings)
      that only superficially resembles MilkDrop concepts. Since it's
      valid JSON, loadPresetFile's JSON.parse succeeds and it never
      even reaches the MilkDrop-conversion fallback or the warp/comp
      shader-repair checks (this file has no warp/comp keys at all).
      The actual bug: main.js's loadPresetFile called goToPreset(...)
      without awaiting it - when visualizer.loadPreset() then threw
      inside Butterchurn's own preset-application code (confirmed:
      "Unexpected keyword 'return'", from trying to compile this
      preset's made-up perFrame arrays as EEL2 equations), that became
      an unhandled promise rejection instead of reaching loadPresetFile's
      own try/catch - so LOAD_PRESET_ERROR: never fired, but the
      preset was still added to names/resolvedPresets/nameSet
      beforehand, so it silently appeared in the preset list (and
      would have appeared in the new Loaded tab) while the visualizer
      itself never actually switched to it (no PRESET_NAME:, window
      title unchanged) - zero feedback either way. This is also the
      direct answer to "when loaded can it immediately switch?" - yes,
      goToPreset(index, 0) already uses a 0-second blend, i.e. an
      instant cut, when a load actually succeeds; this bug is why a
      failed one looked like nothing happened instead of erroring OR
      switching.
      Fixed: goToPreset(...) is now awaited inside a nested try/catch
      that rolls back the names/nameSet/resolvedPresets additions and
      re-throws into the existing outer catch on failure - a preset
      that fails to actually apply no longer lingers in the list (or
      Loaded tab) looking usable, and now correctly produces a
      LOAD_PRESET_ERROR: toast like every other failure path already
      did. Required `npm run build` in src/web/ before the fix took
      effect in the Flatpak build - flatpak-builder only ever copies
      whatever's already in src/web/dist/ (install_subdir in
      meson.build), it never runs Vite itself; noted in memory since
      it's an easy step to miss on any future main.js change.
      Verified in the sandbox with the exact reported file: before the
      fix, it silently added to the list with the title unchanged and
      no error; after, a LOAD_PRESET_ERROR: toast fires immediately and
      it's absent from preset_names/user_loaded_presets afterward. This
      specific file still won't ever load correctly, since it's not
      real preset data - MilkDrop-format .milk or actual Butterchurn
      .json presets (the two formats this app has ever supported) are
      needed, not an AI-invented JSON shape resembling one.
- [x] Load Preset - asked ("Does load preset work???"). Verified end
      to end in the sandbox by driving the real loadPresetFile() path
      directly (bypassing only the native GtkFileDialog itself, which
      is standard GTK plumbing) with a real Butterchurn/.json preset
      and a real MilkDrop/.milk preset: both loaded, played
      immediately (window title updated to the loaded preset's name),
      and were appended to the preset list with no JS errors. Works
      correctly for both preset formats.
- [x] "Section for user loaded presets" - requested, built. New
      "Loaded" tab in the preset browser dialog (alongside Presets/
      Favorites/Queue), showing only presets added via win.load-preset
      this session - self.user_loaded_presets, confirmed (not just
      dispatched) via the same PRESET_LIST: re-announcement Load
      Preset already triggers on success: a name is only added once
      it's seen to have gone from absent to present in that list,
      rather than trusting the moment Python asked JS to load it (which
      doesn't yet know if the parse/conversion actually succeeded).
      Deliberately session-scoped only, unlike Favorites (which
      persists to disk) - a loaded preset's actual content only ever
      lives in the webview's JS runtime state, never written anywhere,
      so persisting just the name across restarts would list entries
      that fail to resolve the moment they're picked. A real cross-
      session version would need to persist the original file (or its
      full content), not just its name - not attempted here.
      Verified in the sandbox: starts empty, a confirmed real load
      appears immediately, re-loading the same name doesn't create a
      duplicate entry.
- [x] Removed the disabled "+" (Add to Queue or Playlist) overlay
      button - requested ("disable the plus overlay button. Queues and
      playlists should go through the menu"). It was already
      set_sensitive(False) (never wired up), so this is full removal of
      the dead/inert widget, not a new disabled state. Queue and
      Playlists are already reachable via the hamburger menu (Presets
      submenu > Queue…/Playlists…, see window.ui), unaffected by this.
- [ ] Toolbar Hide Delay - requested ("add setting to control how
      soon top bar hides") - built. New Preferences > Appearance >
      Toolbar > Hide Delay slider (0-10s, 0 = "Never" i.e. stays
      visible, default 3s matching the old hardcoded value) controls
      the same delay that was previously a bare hardcoded `3` in two
      places (toolbar_leave and reveal_toolbar's own
      GLib.timeout_add_seconds calls) - both now go through a new
      shared schedule_toolbar_hide() helper instead of duplicating the
      timer logic. That consolidation incidentally fixed a latent bug
      in toolbar_leave: it used to assign a fresh hide_timer without
      cancelling whatever it already held, so re-entering/leaving the
      toolbar before the first timer fired could leak a duplicate
      pending callback - schedule_toolbar_hide always cancels first,
      same pattern as animate_opacity elsewhere in this file.
      Changing the slider re-arms immediately against the new delay
      (unless the mouse is currently over the toolbar, in which case
      it's left alone until the next real leave) rather than only
      taking effect on the next toolbar interaction. Verified in the
      sandbox: reveal_toolbar/toolbar_leave schedule using the
      configured value, "Never" cancels a pending hide, a new value
      re-arms immediately, no timer leak on repeated toolbar_leave
      calls, and the hovering guard.
- [x] Immersive Mode - requested, built. New win.hidden-mode stateful
      action, a real hamburger menu item (not Preferences-only, unlike
      Transparency Mode) since once it's on, the header bar - and the
      hamburger menu that would otherwise reach Preferences - is gone,
      so the only way back has to work without either: a right-click
      on the content area (on_content_right_click, a new
      Gtk.GestureClick - SECONDARY button, CAPTURE phase, same
      content_box placement and WebKit-hit-testing reasoning as the
      existing drag-to-move gesture right next to it) shows a small
      Gio.Menu/Gtk.PopoverMenu with one "Exit Immersive Mode" item.
      Turned out to need less new code than expected: window dragging
      from anywhere in the content area already existed unconditionally
      (self.get_surface().begin_move(), the drag gesture right above
      the new right-click one) and needed no changes at all. The
      hide/reveal mechanism reuses toolbar_view.set_reveal_top_bars
      rather than adding a parallel one - hidden_mode_changed forces
      it False and hides the nav arrows on enable; the one new piece
      is a hidden_mode_enabled guard at the top of reveal_toolbar
      itself, since every path that would normally re-reveal the
      toolbar (mouse_move, toolbar_enter, schedule_toolbar_hide) already
      funnels through either that method or a no-op-when-hidden hide
      timer, so one guard is enough to stop auto-hide's normal
      "re-reveal on movement" behavior from fighting Immersive Mode's
      "stay hidden regardless of the mouse" one.
      Verified in the sandbox: the action/menu item exist and the menu
      item lands at the right position without disturbing Mirror
      Windows' own positional index (again - see that comment's
      history); enabling actually collapses toolbar_view's top bars;
      reveal_toolbar() and mouse_move() are confirmed no-ops while
      enabled (both left the toolbar collapsed); disabling restores it;
      the right-click handler builds its popover without crashing when
      enabled and does nothing when it's not; and both the pre-existing
      drag gesture and the new right-click gesture are genuinely
      attached to content_box side by side on their own distinct
      buttons.
      Follow-up, two real bug reports plus a naming request all
      together ("the right click does not work. Additionally I cannot
      drag the window around in 'hidden' mode. Also open to different
      names for the mode"):
      Renamed throughout to Immersive Mode (win.hidden-mode ->
      win.immersive-mode, hidden_mode_enabled/_changed ->
      immersive_mode_enabled/_changed, menu label too) - suggested as
      more standard terminology for "hide all chrome, content fills
      everything" (matches Android's own "immersive mode" and similar
      framing in other media apps) and applied directly since a menu
      label/action-name rename is trivial to redo if it's not the
      right call, same reasoning as the earlier Mini Visualizers
      rename.
      Root cause found for both bugs at once: WebKit's own native
      right-click context menu (Back/Forward/Reload/Inspect Element)
      was never disabled anywhere in this codebase - confirmed via
      GObject.signal_lookup that WebKit.WebView's "context-menu"
      signal exists and was unconnected. That default menu takes its
      own pointer grab to show itself, which was very likely
      intercepting the click before it ever reached the CAPTURE-phase
      gesture on content_box (explaining "right click does not work" -
      the *wrong*, native menu was eating the event, not showing
      anything the user would recognize as this app's own), and a
      still-open grabbing menu left over from that would also explain
      "can't drag either" as a knock-on effect, not a separate bug.
      Fixed in webview.py: view.connect("context-menu", lambda *args:
      True) - returning True tells WebKit the request was already
      handled, suppressing its default popup. This makes sense as a
      fix regardless of Immersive Mode specifically, since a browser-
      tab-style context menu never made sense on a music visualizer to
      begin with.
      Verified in the sandbox: the renamed action/menu item resolve
      correctly (old win.hidden-mode name confirmed gone), a handler
      is now genuinely connected to WebView's context-menu signal, and
      the full enable/mouse-move-no-op/disable cycle still works
      end to end under the new names. NOT independently re-verified
      against a real display that right-click/drag now actually work
      as the user experiences them - this fix follows directly from a
      real, confirmed gap (the signal genuinely was unconnected) and a
      strong explanatory mechanism for both symptoms, but doesn't rule
      out a second contributing cause if the user still sees a
      problem after this.
      Second follow-up, a real bug report ("exit button doesn't show
      under cursor, instead at top left of the window"): confirmed via
      direct sandbox introspection that `Gdk.Rectangle(x=..., y=...,
      width=..., height=...)` silently ignores every constructor
      keyword - a PyGObject boxed-type limitation, not something
      specific to this codebase (it even emits a "Passing arguments to
      gi.types.Boxed.__init__() is deprecated. All arguments passed
      will be ignored." warning if you go looking for it) - so
      on_content_right_click's popover was always being pointed at
      (0, 0, 0, 0), i.e. content_box's own top-left corner, regardless
      of the real click position. Fixed by constructing a bare
      Gdk.Rectangle() and setting .x/.y/.width/.height individually
      after construction instead of via kwargs - confirmed this
      pattern actually sets the fields correctly, unlike the kwargs
      form. Verified two ways: directly re-deriving the correct
      rectangle fields, and (more rigorously) driving the real,
      unmodified on_content_right_click through a fully presented
      window and reading back the actual popover's own
      get_pointing_to() - confirmed it now reports the exact click
      coordinates passed in, not (0, 0).
- [ ] Now Playing overlay - requested ("optional music title and
      artwork show in bottom, placement configurable in settings") -
      built. Melange only ever captures raw system audio (GStreamer) -
      it has no idea what's playing or who's playing it, so the only
      realistic source for title/artist/artwork is MPRIS
      (org.mpris.MediaPlayer2.* on the session D-Bus), the standard
      Linux desktop "now playing" interface every major player
      (Spotify, browsers, VLC, Rhythmbox, etc.) implements.
      New now_playing.py module (NowPlayingWatcher): opens the session
      bus, discovers existing org.mpris.MediaPlayer2.* names plus
      watches NameOwnerChanged for new ones, and for each creates a
      Gio.DBusProxy scoped to the org.mpris.MediaPlayer2.Player
      interface specifically (so GDBusProxy's own automatic property-
      caching + g-properties-changed signal does the metadata
      tracking, no manual PropertiesChanged plumbing needed). Whichever
      known player currently reports PlaybackStatus=="Playing" (most
      recently *transitioned into* Playing, if more than one) is "the"
      active one - if none are playing, nothing is shown, rather than
      showing stale paused/wrong-app info. That "most recently
      transitioned into Playing" wording is deliberate, not "most
      recently changed any property" - the latter was the first
      implementation and is wrong: it lets a player's routine,
      unrelated property churn keep perpetually outranking a genuinely
      newly-started one. Artwork (mpris:artUrl, file:// or http(s),
      both seen in the wild against real players) loaded via
      Gio.File.load_contents_async (handles both URI schemes through
      GIO's own VFS, no separate download path needed) into a
      Gdk.Texture, with a generation token guarding against a slow
      late art fetch clobbering a newer track's already-applied art.
      UI: a small translucent card (Gtk.Picture + title/artist
      Gtk.Labels, same visual language as the existing nav-arrow-
      button/playlist_queue_button overlays) added to webview_overlay,
      hidden whenever the feature is off or nothing is playing.
      Settings: new Preferences > Appearance page (also where
      Transparency Mode's group moved to, per "wondering if there
      should be a separate settings tab for appearance" - previously
      lived under Playback) - an Enabled switch plus a Placement
      Adw.ComboRow (Bottom Left/Bottom Center/Bottom Right), no
      hamburger menu entry at all, matching the Transparency Mode
      precedent of settings-only for this kind of toggle.
      Sandbox permission added: --talk-name=org.mpris.MediaPlayer2.*
      in com.cameronlp.Melange.json's finish-args - narrow, read-only-
      in-effect (lets the app query/watch other apps' MPRIS interfaces,
      nothing else).
      Deliberately NOT granted: broad home-directory filesystem access
      (--filesystem=home), which would be needed to load artwork that
      a player caches as a local file:// path (confirmed against a
      real running Firefox instance - its MPRIS art is a
      ~/.mozilla/.../firefox-mpris/*.png path, invisible to the
      sandbox without it). User's explicit choice, weighing "some
      players' local art won't display" against "read access to the
      whole home directory" - title/artist always show regardless, and
      http(s)://-served artwork (confirmed present on at least one
      other real player on this machine, Feishin) is unaffected since
      that only needs the network share already granted. The art
      widget fails closed in this case (stays hidden, no broken-image
      icon, no crash) rather than erroring.
      Verified against real, live, currently-running MPRIS players on
      this machine (not just synthetic fixtures) - detection, title/
      artist extraction, and the file:// art graceful-failure path all
      confirmed end to end this way. One thing that could NOT be
      verified in-sandbox: the multi-simultaneous-"Playing"-player
      tie-break logic specifically, since a same-sandbox mock player
      can't own an org.mpris.MediaPlayer2.* bus name without a
      separate --own-name grant (only --talk-name was requested,
      deliberately, since the real app never needs to impersonate a
      media player) - confirmed this is the sandbox correctly doing
      its job (the mock's owned name never reached
      NowPlayingWatcher.players) rather than a bug, but it does mean
      that one code path is unverified beyond static review.
      Follow-up, all requested in one message ("show when paused?
      selector of the app? text size and color? background toggle?
      both artist and title? cover art? audio time?"):
      - Shows for Paused now too, not just Playing (was hiding on
        pause, which "answer the door" or similar briefly pausing
        made look like the feature just stopped working) - Playing
        still outranks Paused when choosing among several active
        players, same "most recently transitioned into this tier"
        logic as before, now with two tiers instead of one.
      - Source selector: new Adw.ComboRow ("Auto" + one row per
        currently-known player, by its real MPRIS Identity - e.g.
        "Firefox" - not the raw bus name) lets a specific app be
        pinned instead of the automatic Playing-over-Paused/most-
        recent heuristic. Falls back to Auto on its own (both the
        watcher's internal state and the row's own selection) if the
        pinned player disappears, rather than silently showing
        nothing or erroring. The row's model is rebuilt live as
        players come and go (NowPlayingWatcher gained a second
        on_players_changed callback for this) rather than being a
        snapshot from whenever Preferences happened to first open.
      - Show Title / Show Artist / Show Artwork / Show Playback Time /
        Show Background: five independent toggles - each hides its
        own widget outright, and title/artist/artwork additionally
        stay hidden if the current track just doesn't have that data
        even when the toggle is on (an empty artist line, or a broken-
        image icon for a track with no art, would be worse than
        nothing).
      - Text Size (8-24px) and Text Color (Gtk.ColorDialogButton, GTK
        4.10+'s native color picker) apply to title/artist/time
        together via Pango attributes set directly on each Gtk.Label
        (Pango.attr_size_new_absolute + attr_foreground_new) rather
        than injected CSS - simpler API for "these text runs, these
        attributes" than standing up a CssProvider for it.
      - Playback Time ("1:23 / 3:45"): MPRIS's Position property is
        explicitly NOT meant to be tracked via PropertiesChanged per
        the spec (players only signal on a real seek, not
        continuously as it advances), so this is a plain synchronous
        Properties.Get once a second (NowPlayingWatcher.
        get_position_us) rather than interpolated locally - simpler,
        and a once-a-second local D-Bus round trip is cheap enough not
        to bother optimizing away. Off by default (Show Playback Time
        unchecked) since not every player/track supports it and it's
        the one field most likely to just silently not appear.
      Verified against the same real, live Firefox MPRIS session as
      before: source model built from the real player's actual
      Identity, pinning/un-pinning it, all five field toggles, text
      size+color actually landing in the label's Pango attributes, and
      the playback-time mechanism running without crashing (its
      *visibility* depends on whether Position/length are actually
      available, which varies by track/player, so only "ran cleanly"
      was asserted there, not "always shows"). Paused-state ranking
      itself still isn't independently verified beyond static review
      (same sandbox --own-name limitation as before - and pausing the
      user's own real, live playback to test it directly was correctly
      out of bounds).
      Also added: two more Placement options, Top (Left/Center/Right)
      alongside the original Bottom three - requested ("should also be
      able to be played in top too"). Top placements originally got a
      larger top margin (56px vs 12) than bottom ones, an approximation
      of a typical header bar height meant to avoid the header - see
      below, this was wrong and got fixed the same session.
      Follow-up, a real bug report ("many of the apps leave space for
      the top bar... shifted down from the top... especially since the
      top bar fades away and will not block the view"): that 56px top
      margin was exactly this - reserving space against a header that
      already floats over the content and fades away on its own,
      defeating the entire point of extend_content_to_top_edge. Fixed
      to the same plain 12px both top and bottom now use. Also added a
      Font control (Gtk.FontDialogButton restricted to
      Gtk.FontLevel.FAMILY - just the typeface, since style/size are
      already this app's own separate controls) and widened Text Size
      from 8-24px to 8-72px, both requested. Verified in the sandbox:
      top/bottom margins now match, the font family lands in the
      title label's Pango attributes, and the widened slider range
      actually applies up to 72px.
      Follow-up: the same report also named "miniviz graphics" (the
      aux visualizer windows) as shifted down the same way - user
      supplied 3 screenshots (VU Meter, 3D Terrain Spectrogram with
      the header visible, same Terrain window with it faded). Directly
      measured a real AuxVisualizerWindow's widget allocations in the
      sandbox to settle this rather than guess further from the
      screenshots alone: win.drawing_area.get_allocation() reports
      (0, 0, full_width, full_height) - i.e. the actual canvas already
      starts at y=0 and covers the entire window, identically whether
      reveal_top_bars is True or False. So extend_content_to_top_edge
      genuinely works correctly here (confirming the earlier read of
      the code) - there is no GTK layout bug reserving header space.
      The blank gap the screenshots show is coming from inside each
      visualization's own Cairo rendering instead: e.g. VU Meter's
      needle-style gauge (draw_vu_needle) is a compact semicircular
      dial that only occupies roughly the bottom half of its allotted
      cell - normal geometry for that gauge style (an analog meter's
      dial housing is wider than it is tall), not a bug, but it does
      visually read as "space reserved at the top" at a glance. Not
      yet changed - this is a rendering/proportions question for each
      affected visualization individually (which one(s) should use
      more of the available vertical space, and how), not a single
      fix. Deferred pending the user's input on which specific
      visualizations should be adjusted and how.
      Also added, requested ("now play text box width should be
      adjustable"): a Text Box Width slider (10-80 "chars", default
      28 matching the previous hardcoded value) - drives
      set_max_width_chars on all three labels (title/artist/time).
      Deliberately a character-count width (matching how the card was
      already sized) rather than a literal pixel width, so it scales
      naturally with Text Size/Font instead of fighting them. Verified
      in the sandbox that it applies to all three labels together.
      Follow-up, both requested: widened the range further (10-80 ->
      10-200); and gave the card equal 12px margins on both left and
      right regardless of placement/halign ("when it reaches the right
      side, there should be the same gap as there is on the left") -
      previously only the side it was aligned *away* from had zero
      margin reserved, which was fine until a wide enough title (Text
      Box Width turned up, or just a long song title) made the card's
      natural size reach that edge with nothing to stop it.
      Second follow-up, requested ("change font/bold/italic in the
      overlay text"): the Font control's Gtk.FontDialogButton now uses
      Gtk.FontLevel.FACE instead of FAMILY - adds style (Regular/
      Bold/Italic/Bold Italic) selection alongside the typeface, still
      without a size field (Text Size remains the one place that's
      set). self.now_playing_font_family (a bare family string)
      became self.now_playing_font_desc (a full Pango font description
      string sans size, e.g. "Sans Bold Italic") - apply_now_playing_
      text_style now builds one combined Pango.AttrFontDesc (family +
      weight/style + this app's own pixel size, merged) instead of
      separate AttrFamily/AttrSize attributes, since there's no
      standalone "AttrBold"/"AttrItalic" attribute type - bold/italic
      only exist as part of a full FontDescription. Verified in the
      sandbox: the font button reports FontLevel.FACE, picking "Serif
      Bold Italic" produces a font-desc attribute containing all three
      words, and the Text Size slider still overrides whatever size
      the font dialog itself last had.
      Third follow-up, two independent display-behavior requests:
      (1) "only appear when there is a change or pause/play. Display
      then fade out after some time" - new Auto-Hide toggle + Auto-
      Hide Delay slider (1-20s, default 5s). on_now_playing_changed
      tracks a (title, artist, status) key and only treats it as a
      real "change" worth reacting to when that key actually differs
      from last time (so e.g. a Position-only update, if this ever
      gets fed more granular info later, wouldn't spuriously re-trigger
      it) - snaps straight to fully visible on a genuine change (a
      track changing is exactly the moment you want to see it, not
      fade into view) and restarts a countdown to fade back out over a
      fixed 500ms. (2) "option to have the title periodically fade in
      and out" - new Periodic Fade toggle + Fade Interval slider
      (1-15s, default 4s), independent of Auto-Hide - a continuous
      sine-wave opacity cycle (one formula covers the whole fade-out-
      then-back-in cycle, no discrete show/hold/hide state machine
      needed) rather than an event-triggered fade. The two can be
      turned on together, which produces overlapping/unspecified-
      looking behavior since both drive now_playing_box's opacity -
      not guarded against, the user can just not combine them.
      Verified in the sandbox: periodic fade's timer starts/stops
      correctly and genuinely animates opacity through real
      intermediate values (not just toggling state); auto-hide shows
      the card immediately and starts a timer on a real change,
      re-feeding *identical* info does nothing (correctly not treated
      as a new change), the card actually fades below 0.5 opacity once
      the configured delay elapses with no further changes, and a
      subsequent play/pause change immediately re-shows it.
      Also added, requested ("add keyboard shortcuts to more things
      that make sense"): Ctrl+T (win.transparency-mode), Ctrl+I
      (win.immersive-mode - also a second way out of Immersive Mode
      besides the right-click menu, since the header/hamburger menu
      that would otherwise reach this action is gone once it's on),
      and Ctrl+Shift+F (win.show-favorites, following the same "Shift
      adds a related secondary action" pattern Ctrl+Shift+M/Ctrl+M
      already established for Close All Mirrors/New Mirror Window).
      Verified all three resolve via Gtk.Application.get_accels_for_
      action() against the real built app.
- [x] Fixed the Appearance page's tab icon - real bug, not just a
      request: it used "preferences-desktop-theme-symbolic", which
      does not exist in this runtime's icon theme (confirmed via
      Gtk.IconTheme.get_icon_names() - only the non-symbolic
      "preferences-desktop-theme" does), so it was silently falling
      back to some generic/inconsistent icon instead of a real
      symbolic one. Changed to "preferences-desktop-appearance-
      symbolic", which does exist and fits the page's actual name
      better besides. Verified the correct icon name is really present
      in the icon theme in the sandbox.
- [x] Lock Preset now visibly disables the Cycling preferences group
      (Cycle Interval/Cycle Interval Jitter/Transition Blend Time) -
      requested ("if locked preset then disable the cycle intervals
      and transition, they should not be active if preset is
      locked"). Auto-cycling already refused to actually advance while
      locked (next_preset() itself checks preset_locked, and every
      auto-cycle/beat/drop trigger already routed through it via the
      NAV_NEXT debug message) - this was a pure UI-affordance gap, not
      a functional one: the sliders stayed interactive while silently
      having no effect. lock_preset_changed now also sets
      self.cycling_group.set_sensitive(not self.preset_locked).
      Verified in the sandbox: locking/unlocking toggles the group's
      sensitivity both ways.
- [ ] Per-widget FPS setting for the aux visualizer windows - each
      window kind (VU Meter, Peak Meter, X-Y Scope, Spectrum,
      Spectrogram, Terrain, Waterfall, DVD Bounce, Pipes) should be
      able to set its own render/tick rate independently, rather than
      all sharing whatever their current fixed redraw cadence is.
      Requested, not yet designed or implemented - see also the
      already-logged "share same FFT processing" idea above/below,
      which is related (both are about per-window vs. shared timing)
      but distinct (that one's about the audio analysis feeding every
      window, this one's about each window's own draw cadence).
- [ ] Custom fractal visualizer - requested, not yet designed. Would
      need an actual fractal-rendering approach/library (nothing in
      this codebase currently does fractal math) - unclear yet whether
      that means a new aux visualizer window kind (aux_window.py,
      Cairo-drawn like the others) or something WebGL/Butterchurn-side
      (related to the already-logged "fractal Butterchurn preset"
      idea elsewhere in this file, but that one's a MilkDrop preset
      idea, not a real fractal renderer - these may or may not end up
      being the same feature). Needs a decision on approach before any
      implementation starts.
- [ ] Peak Meter bug: reported "mostly red" - not yet investigated.
      Likely the same shape of bug as the earlier Terrain "mostly
      green"/"mostly blue" color reports (a level-to-color mapping
      that's saturating toward one end of its scale for real music
      input), but Peak Meter's own color logic hasn't been checked
      against this specific report yet.
- [ ] Hover Transparency built for the main window (win.hover-
      transparency, a hamburger menu toggle, off by default) -
      requested ("is it possible to make a main window transparency
      mode - full transparency when mouse hovers over"). Confirmed
      feasible with no prior groundwork needed: GTK4 toplevels are
      already alpha-capable under a compositing Wayland/X11 setup with
      no RGBA-visual setup required (unlike GTK3), so `self.
      set_opacity(0.0)`/`(1.0)` on enter/leave is enough - no CSS or
      WebKit background changes needed for a straight 0/1 toggle
      (would matter for a partial/dimmed value, since the webview's
      own `background:black` CSS - index.html - would still show
      through a semi-transparent window; not relevant at full 0/1).
      Deliberately scoped to just the content area (a new
      Gtk.EventControllerMotion, CAPTURE phase for the same WebKit-
      hit-testing reason the existing toolbar-auto-hide motion
      controller already needs it, added to webview_overlay) rather
      than the whole window the way that existing motion controller
      is - the header bar (and its hamburger menu, the only way to
      turn this back off) needs to stay reachable on its own terms;
      including it would mean moving the mouse toward the menu to
      disable the mode triggers the same transparency, forcing a
      blind click. Not yet confirmed against a real display - this
      environment has no way to visually verify hover-triggered window
      transparency, only that it builds cleanly (flatpak-builder's own
      window.ui template compilation, which fails loudly on a bad
      action/widget reference) and the action registers via the same
      stateful-toggle pattern already used elsewhere (Lock Preset/
      Shuffle Presets).
      Follow-up, requested ("is there a slider for it?" -> both
      Opacity Level and Fade Speed): added two sliders to Preferences
      > Playback, in a new "Hover Transparency" group below Beat
      Detection (reusing the existing build_slider_row helper, same as
      Cycle Interval/Mesh Size/etc.) - Opacity Level (0.0-1.0, default
      0.0 "Fully Invisible", matching the original hard-0.0 behavior)
      sets the target opacity used on hover instead of always going
      fully transparent; Fade Speed (0.0-2.0s, default 0.0 "Instant")
      animates set_opacity() toward that target over a GLib.timeout_add
      step timer (16ms tick, same repeating-timeout shape as the DVD
      Bounce/Pipes tick timers in aux_window.py) instead of snapping,
      with 0 staying an instant snap so the default behavior is
      unchanged. Disabling the toggle mid-fade still forces opacity
      back to 1.0 immediately and cancels any in-flight fade timer,
      on purpose - it's a safety net, not something that should be
      slowed down by the user's own fade setting.
      This time actually verified end-to-end in the sandbox (not just
      "builds cleanly"): registered the app's own gresource
      (/app/share/melange/melange.gresource) and set
      PYTHONPATH=/app/share/melange to construct a real MelangeWindow
      via `flatpak run --command=python3`, drove both new slider
      widgets programmatically, toggled win.hover-transparency, and
      asserted actual self.get_opacity() values mid-fade and at
      completion for both the enter (fade to target) and leave (fade
      back to 1.0) paths, plus the instant-mode and disable-mid-fade
      cases. That test run caught a real, unrelated regression from
      when Hover Transparency's own menu item was first added: it
      sits between Shuffle Presets and the Mirror Windows submenu in
      window.ui, which shifted rebuild_mirror_windows_menu's hardcoded
      `section2.get_item_link(4, MENU_LINK_SUBMENU)` off by one -
      construction crashed with AttributeError before ever reaching
      the transparency code. Fixed to index 5, with a comment flagging
      that this positional lookup is brittle and will break again if
      another item is inserted above the Mirror Windows submenu
      without updating it.
      Second follow-up, both requested: (1) inverted the trigger -
      "the transparency should activate when mouse is moved away", so
      on_content_hover_enter now animates back to fully opaque (1.0)
      and on_content_hover_leave animates to hover_transparency_opacity
      - the opposite of the original hover-to-hide direction, better
      suited to "stay out of the way while I'm not looking at it,
      come back when I am" than the original "peek behind it"
      framing. (2) added an Enabled switch to the same Preferences >
      Playback > Hover Transparency group, above the two sliders -
      an Adw.SwitchRow with action-name="win.hover-transparency"
      rather than a build_toggle_row callback (Adw.SwitchRow
      implements Gtk.Actionable, same as the Loop/Shuffle Queue
      Gtk.ToggleButtons elsewhere), so it and the hamburger menu item
      stay in sync automatically in both directions with no extra
      state to reconcile - verified directly (a same-shape SwitchRow
      parented under the real window, since action-name resolution
      needs an actual ancestor chain to the "win" group) that toggling
      either one updates the other and self.hover_transparency_enabled
      correctly.
      Third follow-up, requested ("change it to a general transparency
      mode? except for the top bar. Even when the mouse is there there
      is no fading effect"): dropped hover-triggering entirely -
      renamed win.hover-transparency -> win.transparency-mode (menu
      label now "Transparency Mode") and the underlying state/methods
      to match, and removed the whole content_hover_motion
      EventControllerMotion/on_content_hover_enter/leave machinery,
      since nothing reacts to mouse position anymore. Enabling now
      just fades the content straight to the configured Opacity Level
      immediately, and disabling fades it straight back to fully
      opaque - both via the same Fade Speed setting (no more special-
      cased instant snap on disable; that was only needed to guard
      against the old mouse-position edge case, which no longer
      exists). animate_opacity now targets self.toast_overlay (the
      ToolbarView's "content", below the header bar) instead of self
      (the whole window/surface) - the header bar is a sibling `child
      type="top"` in window.ui, outside toast_overlay entirely, so it
      never changes opacity regardless of the configured level.
      Verified directly in the sandbox: toggling win.transparency-mode
      with zero motion events fired moves toast_overlay's opacity to
      the configured level and back, while self.headerbar.get_opacity()
      stays 1.0 throughout, and on_content_hover_enter/leave no longer
      exist on the window at all.
      Fourth follow-up, a real bug report ("It only fades the
      visualizer, not the window behind it"): fading toast_overlay's
      own Gtk.Widget opacity was necessary but not sufficient - by
      default AdwApplicationWindow's own root CSS node paints an
      opaque theme background *underneath* every child first, so a
      faded child was blending toward that solid color, not toward
      the real desktop behind the window (the window's surface itself
      being alpha-capable, confirmed earlier, doesn't help if
      something opaque is still painted into it). Fixed with a new
      `.transparency-active` rule in style.css (`background-color:
      transparent`, no type qualifier - same reasoning as
      .nav-arrow-button, don't assume the exact CSS node name), with
      the class added/removed on `self` in transparency_mode_changed
      alongside the existing opacity fade, rather than left on
      permanently, so there's no visual risk (e.g. a startup frame
      before content_box has stretched to fill the window) for anyone
      not using the feature. Also set the WebView's own
      set_background_color to transparent RGBA(0,0,0,0) once at
      creation (webview.py) as a defensive belt-and-suspenders fix -
      WebKit paints its own opaque backing color wherever the page
      hasn't painted yet otherwise, independent of GTK's own ancestor-
      opacity compositing.
      Verified in the sandbox that the CSS class is added/removed
      correctly on enable/disable and that the webview's background
      color is really alpha 0. Still NOT visually confirmed against a
      real compositor/desktop - this environment has no way to
      screenshot what's behind the window, only that the mechanism
      (transparent window background + transparent webview backing +
      faded content) is now the standard/correct GTK4 approach for
      this effect, matching how transparent-window apps are normally
      built.
      Fifth follow-up, requested ("remove Transparency Mode from the
      main drop down menu, should only be in settings"): removed the
      win.transparency-mode item from window.ui's hamburger menu
      entirely - Preferences > Playback > Transparency Mode's Enabled
      switch (already bound via action-name) is now the only way to
      turn it on/off. Fixed rebuild_mirror_windows_menu's positional
      section2.get_item_link index back down from 5 to 4 (Load Preset,
      Presets submenu, Lock Preset, Shuffle Presets, then Mirror
      Windows submenu again - Transparency Mode no longer sits between
      them). Verified in the sandbox: window construction succeeds
      (the index resolves), the menu's section item labels no longer
      include "Transparency" anywhere, and the action/Preferences
      switch path still works end to end with the menu item gone.
      Sixth follow-up, a real bug report ("when transparency is first
      turned on in settings, complete transparent and opacity slider
      does not help. Toggling it on/off again fixes"): the Opacity
      Level slider's callback only ever did `setattr(self,
      "transparency_opacity", value)` - it never re-applied that value
      to the actual widget while the mode was already on. The *only*
      code path that ever pushed self.transparency_opacity into a real
      opacity change was transparency_mode_changed (toggling the mode
      itself), which is exactly why toggling off/on "fixed" it - that
      was never a fix, it was the only way the value was ever actually
      used. Fixed by having the slider's callback apply the change
      live (self.toast_overlay.set_opacity(value)) whenever the mode
      is currently enabled, also cancelling any in-progress
      animate_opacity() fade first - without that, a fade still
      chasing the *old* target (captured as a local variable when the
      mode was last toggled on) would keep overwriting the manual
      drag on its next tick. Verified in the sandbox: enabling at the
      default (0.0) is still fully invisible as before, but now
      dragging the slider while already enabled changes the real
      opacity immediately (previously a no-op), repeated drags all
      apply, dragging while disabled only stores the value without
      touching opacity, and re-enabling then picks up whatever was
      last stored - covering the original bug report plus every
      adjacent case that fix could have broken.
      Follow-up, requested ("default opacity mode when enabled should
      be 50%"): changed the Opacity Level default from 0.0 ("Fully
      Invisible") to 0.5, both self.transparency_opacity's initial
      value and the slider's own starting position - enabling
      Transparency Mode for the first time now fades to 50% instead of
      fully invisible. Verified in the sandbox that the stored default,
      the slider's starting value, and the actual applied opacity on
      first enable are all 0.5.
- [ ] Follow-up on Pipes' beat-reactive rotation, all requested:
      given its own independent Beat Rotation switch (previously
      bundled under the same "React to Beats" toggle as the pipe-spawn
      burst - renamed to Beat Spawn now that there are three separate
      beat reactions), plus a new Beat Zoom - a brief decaying zoom
      punch-in on a detected beat, added on top of the user's own Zoom
      setting rather than overwriting it, same "decaying velocity/
      boost, not a snap" shape as the rotation kick. Beat detection
      itself (the rolling-average comparison) now always runs
      regardless of which of the three switches are on, so each
      reaction is genuinely independent rather than needing Beat Spawn
      on as a prerequisite for the others to fire; fixed a real bug
      surfaced by this restructuring - disabling Beat Spawn used to
      clear pipes_energy_history, which would have reset Beat
      Rotation/Beat Zoom's own detection state too since they now
      share it.
      - 2026-12-19: Pipes was removed (docs/mini-viz-gl-rewrite.md).
- [ ] **REVERTED**: the notify::is-active-based popover-dismiss
      safeguard (see below - was meant to close the settings popover
      when the window loses focus, e.g. clicking over on a different
      window) made things *worse*, reported immediately: the settings
      gear stopped opening the popover at all. Root cause: opening a
      popover can itself cause a transient is-active=False
      notification on its own parent window under GTK4/Wayland (a
      known rough edge, not unique to this code), which meant the
      handler was popping the popover back down the instant it opened
      - before it was ever visibly seen, reading as "doesn't open."
      Backed out entirely (both the notify::is-active connection and
      its handler) rather than attempt a patched version (e.g. a
      grace-period delay) in the same breath - a second guess risked
      shipping a second unverified regression on top of the first,
      with no way to click-test either one in this environment. The
      CAPTURE-phase click-gesture fix from before that attempt is
      still in place and presumably still the only safeguard active;
      whether it alone is sufficient, or the original "click a
      different window" report needs a *correctly-implemented*
      version of the focus-loss idea, is still open.
- [ ] X-Y Scope's Color Mode now also defaults to Solid rather than
      Rainbow (matching Oscilloscope and Vector Scope, previously the
      only two exceptions) - requested; its classic look is understood
      to be the plain green Lissajous trace (self.color's own default,
      "#33cc55"), not a rainbow one.
- [ ] Vector Scope's Color Mode now defaults to Solid rather than
- [ ] Vector Scope's Color Mode now defaults to Solid rather than
      Rainbow (Oscilloscope was already the one other exception, for a
      different reason - see its own note) - requested; its
      persistence-trail cloud was judged to read more clearly as one
      coherent shape in a single color than with each dot's color
      cycling independently.
- [ ] VU Meter given the same lagging Peak Hold indicator Peak Meter/
      Spectrum already have (Bars: a hold line above the fill; LED
      Segments: an outlined segment at the hold position; Needle
      skipped - a real analog dial doesn't have a peak-hold needle the
      way bar/LED hardware meters have hold lines) - reuses the same
      generic update_peak_hold/peak_hold_seconds every other hold
      marker in this file already shares.
- [ ] Pipes' camera rotation now reacts to beats too, on request ("x
      and y rotation" - azimuth and elevation both) - the same beat
      detector already driving the pipe-spawn burst (pipes_tick) now
      also kicks pipes_beat_spin_boost (added straight into the
      azimuth auto-rotate speed) and pipes_beat_tilt_velocity (a
      random +/-8deg/sec nudge applied to elevation) on every
      detected hit, both just decaying velocities added on top of the
      normal auto-rotate motion rather than snapping to a specific
      angle - reads as "the rotation reacted to that hit," not a
      jarring jump-cut. Gated the same way plain auto-rotate already
      is (paused during a manual drag, off entirely if Auto-Rotate
      itself is off) rather than fighting either.
      - 2026-12-19: Pipes was removed (docs/mini-viz-gl-rewrite.md).
- [ ] Fixed a real theme bug across several kinds: axis/reference
      lines (Terrain/Waterfall's draw_3d_axes, X-Y Scope/Vector
      Scope's crosshairs, Oscilloscope's center line, the VU needle's
      dial scale/ticks, Pipes' grid wireframe) and peak-hold markers
      (Peak Meter's hold line, Spectrum's per-bar hold caps in both
      Bars and Smooth styles) were still a plain translucent white
      regardless of theme, left over from before canvas backgrounds
      became Light/Dark/Follow-System-reactive - reported as
      unreadable in light mode (near-white marks on a near-white
      background). Added canvas_foreground_rgba (the counterpart to
      canvas_background_rgb) and switched all of the above to it -
      near-black in light mode, near-white in dark mode, same alpha
      either way. Decorative fills (bar/LED zone colors, the DVD
      wordmark's own text, Tux's eyes, etc.) were deliberately left
      alone - they're not reference marks, and several already carry
      real meaning (VU/Peak Meter's zone colors) that theme-tinting
      would muddy for no reason.
- [ ] Spectrogram given a Speed setting (0.25x-4x, requested) - a
      multiplier on how often update_spectrogram_columns actually
      appends a new column (dividing SPECTROGRAM_FRAME_INTERVAL by it),
      not on how much history SPECTROGRAM_COLUMNS keeps - controls how
      fast it scrolls through that history, not how much of it there
      is.
- [ ] **BUG**: settings popover (the gear button every aux window has)
      still reported as not closing on an outside click. A belt-and-
      suspenders fix was already attempted for this earlier (a
      CAPTURE-phase Gtk.GestureClick on the whole window, popping the
      popover down on any press without claiming the sequence - see
      the "settings gear doesn't open" writeup further down this
      file) and seemed to address the original report, but it's
      apparently still not working, or not working for every kind.
      Not yet re-investigated - candidates worth checking: whether the
      newly-added GestureDrag (rotate) and Gtk.EventControllerScroll
      (zoom) controllers on Terrain/Waterfall/Pipes' drawing_area,
      added since that original fix, interfere with the CAPTURE-phase
      click controller's own event delivery in some way the simpler
      kinds don't hit; or whether the issue was never actually fixed
      for every kind in the first place and this is a re-report of
      the same unresolved bug rather than a new regression. This
      environment has no way to click a real running popover to
      confirm either way.
- [ ] Real, tested fixes/additions from this round, all requested:
      - 3D Waterfall: fixed stray wireframe lines cutting across tall
        peaks (once Height was added) - an earlier version drew every
        cell's fill in one full depth-sorted pass, then every cell's
        outline in a *second*, fully separate pass after it,
        regardless of depth; a farther quad's outline (e.g. the
        mostly-hidden side of a tall peak) could then get painted
        *after*, and on top of, a nearer quad's already-correct fill.
        Interleaved into one pass (fill then outline per quad, in
        depth order) so occlusion is correct again.
      - Spectrogram/Terrain/Waterfall given a "High Level" setting
        (scale_level_for_color) - remaps a chosen level to read as the
        top of the color scale instead of requiring a true 1.0 reading
        to ever show the hottest color, letting the visible color
        range be dialed in against whatever a track's real levels
        typically reach. Defaults to 1.0 (today's original behavior,
        unchanged) rather than a lowered default, so this is purely an
        added control, not a changed default.
      - Pipes given Tube Shading (on by default) - a thin, semi-
        transparent light stroke offset to one side of each segment,
        mimicking a specular highlight along a cylinder - the cheapest
        plausible stand-in for real lighting Cairo has no model for,
        requested as "shading/reflection."
      - Spectrum given a lagging Peak Hold indicator per bar (reuses
        update_peak_hold/peak_hold_seconds, the same generic logic and
        settings field the Peak Meter window already has) and a Style
        choice - Smooth, a continuous Catmull-Rom-spline curve through
        the same per-bar levels (with a real left-to-right rainbow
        gradient fill in Rainbow mode, via Cairo's own LinearGradient,
        since there's no longer a per-bar boundary to color
        independently once it's one filled shape) - alongside the
        original Bars.
      - Every aux window's canvas background is now theme-reactive
        (canvas_background_rgb, reading
        Adw.StyleManager.get_default().dark fresh each draw - the same
        property window.py's own header-tinting already uses) instead
        of one of a few near-identical hardcoded dark grays regardless
        of the app's Light/Dark/Follow System setting. DVD Bounce is
        the one exception - its background is already a user-set
        color (dvd_bg_color), so this would override an explicit
        choice rather than respect it.
- [ ] A "coordinator" window to launch/toggle every visualizer type
      from one place, including the main Butterchurn visualizer
      itself - requested. Today, opening each of the 11 aux window
      kinds (VU Meter/Peak Meter/X-Y Scope/Oscilloscope/Vector Scope/
      Spectrum/Spectrogram/3D Terrain Spectrogram/3D Waterfall/DVD
      Bounce/Pipes) means digging through the hamburger menu's
      "Visualizer Windows" submenu one at a time - that submenu has
      grown to 11 entries and counting, and there's no single place to
      see or manage what's currently open across all of them at once.

      Straightforward to build on existing infrastructure: each aux
      window kind is already backed by one stateful GAction
      (win.show-<kind>, AUX_WINDOW_ACTIONS in window.py) whose state
      already stays correctly in sync in both directions - toggled on
      opens the window, toggled off (or the window's own close button,
      via aux_window_closed) flips the action back off - so a
      coordinator dialog's rows could just be Gtk.Switches bound
      directly via action_name="win.show-<kind>" (GTK's own built-in
      switch-to-stateful-action binding), no new sync/glue code needed
      for the aux-window rows themselves. A dialog in the same style
      as the existing Preferences/Playlists ones (Adw.PreferencesDialog
      or Adw.Dialog + Adw.PreferencesPage, one row per kind, maybe
      grouped - meters/scopes/spectrum-family/screensaver-style) would
      fit the app's existing patterns.

      One real design question, not yet resolved: what "toggling
      Butterchurn" from this window would actually mean, since the
      main visualizer isn't an aux window - it's the primary
      MelangeWindow itself, the one every aux/mirror window's own
      close-request cascade depends on, and closing it quits the
      whole app (on_close_request). Candidates: (a) present()/focus
      it if it's behind other windows or minimized - the least
      surprising option, but a weak fit for a toggle *switch*
      specifically; (b) a genuine pause/resume of Butterchurn's own
      rendering (freeze the WebGL canvas) while leaving the process
      and window alive - more work (would need a JS-side pause hook
      main.js doesn't have today) but a real toggle in the way the aux
      windows' own switches are; (c) toggle fullscreen. Needs deciding
      before implementation, not just picking one blind.
- [ ] Share one FFT computation across the aux windows that each run
      their own right now, requested - Spectrum, Spectrogram, Terrain,
      Waterfall, and Pipes (aux_window.py) each keep an entirely
      separate self.spectrum_buffer and independently run fft() on it,
      even though every one of them is analyzing the exact same live
      audio stream (window.py's forward_audio_to_aux_windows pushes
      identical chunks to all open aux windows via push_audio). With
      several of these kinds open at once - a real scenario now that
      there are five of them - that's the same 2048-sample Hann-
      windowed radix-2 FFT recomputed redundantly, once per window,
      every ~50-80ms each. Real fix would move the FFT up a level -
      computed once per audio chunk in window.py (or a small shared
      helper aux windows pull from) and handed to every open FFT-
      consuming aux window, rather than each one owning its own
      buffer/FFT call - not attempted yet since it means restructuring
      where spectrum_buffer/fft() actually live (out of
      AuxVisualizerWindow and into something MelangeWindow owns and
      distributes), not a small change.
- [ ] Pipes reported as still not reactive enough even after the
      per-band gain compensation, stronger speed/width/turn-chance
      multipliers, and turn-probability-driven-by-band-level changes
      above - not yet revisited in more depth. Worth trying next,
      roughly in order of likely impact: (1) confirming with the user
      whether this is post-rebuild (the gain-compensation fix needs a
      fresh install to take effect) before assuming the fix itself
      fell short; (2) tuning PIPES_BAND_GAINS further against real
      music rather than the synthetic test signal used to verify the
      pipeline mechanically works (a sawtooth-like repeating pattern,
      not representative of real spectral balance); (3) an adaptive
      per-band normalization (track each band's own recent rolling
      max/average and react to *relative* changes within that band's
      own range, rather than comparing against one fixed absolute
      scale calibrated for a full-scale sine) instead of/alongside
      fixed gains, which would adapt to whatever's actually playing
      rather than needing hand-tuned constants at all.
      - 2026-12-19: Pipes was removed (docs/mini-viz-gl-rewrite.md).
- [ ] 3D Waterfall built - a new aux window kind, distinct from the
      existing 3D Terrain Spectrogram: same rows-of-FFT-magnitude-
      over-time data, same rotatable oblique camera (project_3d_point,
      generalized when Terrain was built to take azimuth/elevation
      explicitly rather than reading a single shared value, exactly so
      more than one such window could exist), and the same render-to-
      cached-surface pattern (waterfall_surface/waterfall_dirty,
      mirroring terrain_surface/terrain_dirty) - but flat rather than
      height-extruded: magnitude reads purely as color
      (gradient_color, its own separate Low/High pair from Terrain's)
      on a flat plane, the same per-cell block-color look the 2D
      Spectrogram's own heatmap already has, just projected through a
      rotatable camera instead of drawn straight onto the canvas.

      Needed per-cell (not per-row, unlike Terrain) depth sorting: a
      flat plane's own rotation can put a far corner of one row closer
      to the camera than a near corner of another once azimuth departs
      from 0, so painter's algorithm has to operate on individual
      quads (row_count-1 x bin_count-1 of them) rather than whole rows
      to stay correct at arbitrary angles. Cell fills are drawn with
      antialiasing off specifically (only for those fills, restored
      right after) - adjacent quads share exact corner coordinates,
      but antialiased edges between differently-colored neighbors
      still left faint seams otherwise; crisp edges read as one
      continuous tiled surface instead. Given a steeper default
      elevation (55° vs Terrain's 28°) and an elevation floor of 10°
      (vs Terrain's -10°) - a flat plane viewed too edge-on is far
      harder to read than a ridge relief is at the same angle, since
      there's no height to hint at the surface's own orientation.
      Verified against real fabricated row data through the actual
      rendering path (not just "no exception") - confirmed varied
      colored output.

      Given a Rainbow palette option on request, alongside the
      existing Low/High Gradient one - a full hue sweep
      (rainbow_color, colorsys.hsv_to_rgb: red at full scale down
      through orange/yellow/green/cyan to blue-violet at silence,
      brightness rising with level) rather than a 2-stop lerp between
      two fixed endpoints, the classic "rainbow spectrum analyzer"
      look. Added to Spectrogram and Terrain too (a Palette dropdown,
      PALETTE_CHOICES, each kind's own field -
      spectrogram_palette/terrain_palette/waterfall_palette), not just
      Waterfall - defaults to Rainbow on all three now, on request
      ("rainbow option for all spectrogram[s]"). Waterfall additionally
      given a Textured toggle (default on) - a thin dark outline
      stroked around every cell after all the fills, in a second pass
      (antialiasing switched back on just for that pass) rather than
      interleaved with the fills, so the surface reads as a tiled grid
      instead of one smoothly blended blob, the way "other audio
      visualizers" tend to render this kind of display; off reverts to
      the original smooth-blend look.

      Then extended further on request ("rainbow color scheme option
      for all the mini visualizers") to every other kind that already
      had a plain Color setting - X-Y Scope, Spectrum, VU Meter
      (needle style only - bars/LED intentionally keep their fixed
      green/yellow/red zone colors, since those carry real meaning
      about headroom/loudness that a rainbow would erase), Oscilloscope,
      and Vector Scope - via a shared Color Mode dropdown
      (COLOR_MODE_CHOICES: Solid/Rainbow, one shared self.color_mode
      field, the same way self.color itself is already shared generic
      state across these kinds) added right alongside each kind's
      existing Color row. What "rainbow" means differs by kind, since
      a continuous single-color stroke can't have a color that changes
      along its own length: Spectrum bars are colored by bar position
      (a stable gradient across frequency, not fluctuating with
      loudness - the classic rainbow-EQ look); X-Y Scope/Oscilloscope
      traces and Vector Scope's dot cloud are colored by sample index
      within the current chunk (a moving "rainbow comet trail" instead
      of one flat trace color), drawn as many short per-point-colored
      segments/dots instead of one batched stroke/fill, which does
      cost more draw calls than the solid-color path; VU Meter's
      needle is colored by its own live level, the same "hue by
      magnitude" idea Terrain/Waterfall/Spectrogram use.

      Oscilloscope specifically defaults to Solid rather than Rainbow
      (unlike every other kind above) - its Time Base can run up to
      2048 points per channel, and rainbow mode there would mean
      thousands of individual stroke() calls every redraw at the same
      unthrottled audio-chunk-driven rate already identified as the
      likely cause of the flat Spectrogram's own reported lag (see
      the **PERF** entry under Urgent) - defaulting it off avoids
      reintroducing that same class of problem by default; still
      selectable for whoever wants the trail look enough to accept the
      cost.

      A follow-up batch after that, all requested: Terrain's rainbow
      coloring was reported as reading "mostly just blue" - traced to
      coloring each ridge by that row's *average* level across every
      bin, when most individual frequency bins are quiet at any given
      moment even when the track isn't, dragging almost every row
      toward the low (blue-violet) end of the hue sweep almost all the
      time. Switched to that row's *peak* level instead - did *any*
      frequency in it hit hard - which uses the rainbow's actual range
      far better; affects the Gradient palette's look too since it's
      the same underlying value, which is a fair trade given both were
      using the same flawed "average" logic before.

      Waterfall given real Height (waterfall_height_scale, a settings
      slider, default 0.5) - each grid point's own Z now comes from
      that exact cell's own level (not a per-row average, unlike
      Terrain), turning the previously flat colored plane into a
      genuine height-mapped mesh without losing its per-cell color/
      texture, combining what were previously two separate ideas
      (Terrain's height, Waterfall's per-cell color) into one surface.
      0 keeps the original flat look.

      Terrain, Waterfall, and Pipes all given Zoom (a settings slider
      plus scroll-wheel support - Gtk.EventControllerScroll added
      alongside each one's existing rotate-drag gesture, clamped to
      0.4x-3.0x, reset by each kind's own Reset View button) and an
      axes/frame option: Terrain and Waterfall get real labeled
      reference axes (draw_3d_axes, a new shared helper - Frequency/
      Time, plus a Level axis when there's a height dimension to show,
      drawn fresh onto the visible frame every time rather than baked
      into either one's cached render surface, the same reasoning
      Vector Scope's own axis crosshair already uses); Pipes gets a
      wireframe outline of its cube grid's own boundary instead (Show
      Grid) - there's no single meaningful "zero" origin for a
      literal X/Y/Z axis triple to anchor at in a walked grid the way
      there is for a magnitude/frequency/time plot.

      Pipes' colors now pulse too (Pulse Color, on by default,
      alongside the existing Pulse Tube Width) - brighter toward
      vivid on a loud moment for that pipe's own band, dimmer toward
      dark on a quiet one, the same band_level already driving speed
      and width, just applied a third way.

      X-Y Scope given a Line Width setting (previously a hardcoded
      1.0).
- [ ] A 3D X-Y Scope and a 3D Vector Scope, requested - not yet built,
      no design decided. The existing X-Y Scope/Vector Scope are both
      flat 2D plots (L vs R, or the rotated Mid/Side goniometer); a
      "3D" version presumably adds time as a third axis - e.g. a
      ribbon/tube tracing L/R (or M/S) through recent history instead
      of only ever showing the current instant, viewed through the
      same rotatable oblique camera (project_3d_point) the other 3D
      kinds already share. Would need its own rolling sample-history
      buffer (closer to Oscilloscope's scope_left/scope_right than the
      plain X-Y Scope/Vector Scope's own "just the current chunk"
      approach) to have enough depth to actually show as a 3D path
      rather than a flat instant.
- [ ] `badShaderPattern`'s belt-and-suspenders check (main.js,
      `window.loadPresetFile`, see the bvecN &&/|| bug in Done) has a
      false-positive case, found by batch-converting a large random
      sample (800 files) of a real-world preset collection
      (`presets-cream-of-the-crop`, external to this repo) through
      `convertPreset` + `repairBadShader` and checking the result:
      3/800 (all by the same author, "amandio c, flexi") were flagged
      and would be refused, but their converted GLSL is actually
      valid. The regex (`/bvec[234]\s*\([^;{}]*?\)\s*(&&|\|\|)/`) only
      checks "does a `bvecN(...)` call appear, followed eventually by
      `&&`/`||` after some balanced parens" - it doesn't verify the
      `&&`/`||` actually applies to the `bvecN(...)` result itself.
      These presets' converted shaders legitimately construct a
      `bvecN(...)` from scalar-bool component expressions where one
      component happens to itself be a `scalarBool && scalarBool`
      sub-expression - e.g.
      `bvec3(tile1, tile2, (bool(...) && tile2))` - which is valid
      GLSL (scalar && scalar), but trips the regex because a `)` +
      `&&` sequence still occurs somewhere inside the outer
      `bvecN(...)` call's argument list. Not fixed - the existing
      check is deliberately conservative ("refusing to load is much
      safer than risking the renderer hang"), and a more precise
      fix would need to track paren nesting depth relative to the
      bvecN call's own top-level argument boundaries (distinguishing
      "&&/|| immediately after the bvecN call closes" from "&&/||
      inside one of its arguments") rather than trying to patch the
      regex. Low impact (0.4% of a large real-world sample) - noted
      here rather than fixed blind, since this environment can't
      actually render the "fixed" GLSL in WebGL to confirm a change
      doesn't let a genuinely bad case back through.
- [ ] Add a maximize button to the primary window too - currently only
      the mirror window has one (it needed a dedicated header button
      since it has no native decorations either; the primary's own
      header bar is hidden/auto-hide with no visible window controls
      at all today, so this needs a similar explicit affordance -
      likely a toolbar button and/or a menu entry, alongside or
      instead of relying on a window-manager keybinding).
- [ ] Translation support - the GNOME-app-template scaffolding for
      this is already present (po/meson.build, po/LINGUAS,
      po/POTFILES.in, `translatable="yes"` markers throughout
      window.ui, `from gettext import gettext as _` used for a few
      strings in main.py) but po/LINGUAS is empty - no language has
      actually been translated yet. More importantly, POTFILES.in only
      covers window.ui + main.py + window.py; checked and virtually
      none of window.py's own user-facing strings (toasts, tooltips,
      dialog headings/bodies, row titles - most of what's been added
      this session, since most new UI was built directly in Python
      rather than window.ui) are actually wrapped in `_()` at all, and
      mirror_window.py (also all-Python) isn't in POTFILES.in or
      gettext-wrapped either. Real translation support means auditing
      and wrapping those strings, not just adding language files.
- [x] Reduce audio-bridge overhead further - `send_audio_to_webview`
      (window.py) calls `webview.evaluate_javascript()` with a fresh
      JS source string (`receiveAudio('<base64>')`) built fresh for
      every audio chunk (tens of times/sec while audio is playing).
      WebKitGTK's C API has no way to invoke a JS function with an
      out-of-band argument - the payload has to be embedded as a
      string literal in the source - so JavaScriptCore parses/compiles
      a "new" script on every single call instead of reusing one. Two
      other real inefficiencies in the same path were found and fixed
      (see Done: ring-buffer PCM queue, transferable postMessage), but
      this one would need a different transport (e.g. a local
      WebSocket from Python to a JS-side listener) to actually avoid,
      which is a bigger change than fits alongside the other two.
      Obsolete 2026-11-24: the WebKit audio bridge no longer exists -
      audio goes straight to libprojectM.
- [ ] A larger preset browser window - the dialog itself is still a
      fixed 560x560 even now that it holds three tabs (Presets/
      Favorites/Queue, see Done) rather than just one list; worth
      revisiting now that there's more to fit.
- [ ] Optional "now playing" overlay in the corner of the canvas
- [ ] Frequency-range control for what feeds the visualizer (so presets that only react to bass, etc. can be tuned)
- [ ] Logo + symbolic icon polish - the scalable app icon was replaced (Bottles-based, data/icons/hicolor/scalable/apps), but the symbolic icon at data/icons/hicolor/symbolic/apps/com.cameronlp.Melange-symbolic.svg is still the original template placeholder and doesn't match
- [x] Cursor auto-hide in fullscreen - WebKit manages its own cursor over page content and overrides host-level GtkWidget.set_cursor(), so this needs to be driven from inside the page (JS toggling a `cursor: none` CSS class) instead
      Update 2026-11-24: WebKit is gone - the visualizer is a Gtk.GLArea
      now, so GtkWidget.set_cursor should simply work.
      Requested again ("make mouse disappear in fullscreen") - so it
      apparently still doesn't in practice. Current code: hide_toolbar
      (window.py) sets a "none" cursor on the window when the header
      auto-hides in fullscreen, and mouse_move/toolbar_enter restore it;
      mirror_window.py does the same; aux_window.py (mini visualizers)
      doesn't hide it at all. Likely causes to check on a real desktop:
      it's tied to the header's Hide Delay, so with Hide Delay = Never
      the cursor never hides; the cursor only hides once the header has
      hidden, not after its own idle time; something (an overlay widget,
      the sidebar, a popover) may set its own cursor. Probably: hide the
      cursor after a short idle time in fullscreen independently of the
      header (own timer, any mouse movement shows it again), in the main
      window, mirrors and mini visualizers alike.
      Done 2026-11-25: new src/cursor_hider.py (FullscreenCursorHider),
      used by the main window, mirrors and mini visualizers: in
      fullscreen the pointer hides after 2 s without real movement,
      independent of the header's Hide Delay, and only over the
      visualizer (not the sidebar or an open menu/settings popover).
      Likely cause of it not working before: every motion event un-hid
      the pointer before the movement check, and GTK sends synthetic
      motion events when the layout under the pointer changes - e.g. the
      header hiding - so hiding undid itself. The hider is now the only
      code that sets the pointer, and ignores movement under 3 px.
      Verified headless (13/13); confirm on a real desktop.
- [ ] Reduce memory usage further - real measurement (not guessing) already found and fixed several things: eager loading of the whole baron preset pack at startup, GC churn in the audio hot path, and some unused WebKit persistence/features (see Done). What's left is WebKitGTK's own multi-process baseline itself (UI + network + web-content processes, each a full engine instance) - measured at roughly 500-650MB total for a single window even after the above fixes. Trimming that further means either the WebSocket audio-bridge change above, or the native-rendering direction below; see that for the real lever.
      Update 2026-11-24: with WebKit removed, Melange measured ~195 MB
      RSS in a single process (was ~700 MB across Python + two WebKit
      processes) and ~26% of one core (was ~56%), headless with audio
      playing.

### Visualizer settings ideas

- [ ] Silence auto-pause - freeze/dim rendering when no audio is detected for a while, to save CPU/GPU
- [ ] Global post-processing tint/gamma - a brightness/color adjustment layered on top of whatever the preset renders
- [ ] Shuffle pool weighting/exclusion - let shuffle skip specific packs (e.g. exclude baron), or restrict it to favorites only now that those exist
- [ ] Setting to respond to bass beats - requested, details not yet
      specified. Relevant existing code: src/web/main.js's beat
      detection (beatAnalyser, fftSize 256) already has a "bassEnergy"
      in energy mode, but it averages the first 8 bins, which at
      44.1kHz is roughly 0-1.4kHz - a lot wider than "bass" (kick/sub
      sits around ~40-150Hz, i.e. only the first 1-2 bins at this FFT
      size, so a real bass-only band likely wants a larger fftSize or
      a lowpass BiquadFilterNode in front of a dedicated analyser).
      Tempo mode uses spectral flux over all bins, with no band
      restriction at all. Open questions: whether this means (a) a
      bass-only/frequency-band option for the existing beat detection
      (which currently only drives preset auto-cycle), (b) a new
      reaction to bass hits in the visuals themselves (e.g. a bass
      boost to the audio fed to Butterchurn, or a brief zoom/flash
      punch like Pipes' Beat Zoom), or both.

### Bigger feature ideas

- [ ] Reconsider the aux visualizer windows' architectural strategy,
      requested - specifically: should they split out into a separate
      project, and independent of that, being able to run them
      *without the main Butterchurn visualizer running at all*. Not a
      small ask - real coupling exists today between
      AuxVisualizerWindow (aux_window.py) and MelangeWindow
      (window.py) that any answer here has to reckon with:
      - `AuxVisualizerWindow.__init__(self, primary, kind, **kwargs)`
        takes the main window as `primary` and constructs itself with
        `application=primary.get_application()` - it needs a live
        Adw.Application (currently always MelangeWindow's own) to
        exist at all, and `on_close_request` calls back into
        `primary.aux_window_closed(...)` to keep the main window's
        own tracking dict in sync.
      - Aux windows have **no audio capture of their own** - they're
        purely passive `push_audio(left, right)` receivers. The one
        real GStreamer capture pipeline (`start_system_audio`/
        `on_audio_sample` in window.py) lives entirely inside
        MelangeWindow and feeds both the main webview
        (`send_audio_to_webview`) and every open aux window
        (`forward_audio_to_aux_windows`) from the same chunks - there
        is no path today where audio capture runs without the main
        window (and its webview/Butterchurn) existing first.
      - Every aux window is opened via a `win.show-<kind>`
        `Gio.SimpleAction` registered *on MelangeWindow itself*
        (`AUX_WINDOW_ACTIONS`), tracked in MelangeWindow's own
        `self.aux_windows` dict, and MelangeWindow's own
        `on_close_request` cascades to close every open aux (and
        mirror) window - closing the main window currently means
        closing everything, by design.
      - `main.py`'s `do_activate()` unconditionally creates a
        MelangeWindow (which builds the full WebKit webview and starts
        audio capture as part of its own construction) - there's no
        alternate entry point or flag that skips the webview/Butterchurn
        and starts, say, just audio capture plus an aux-window shell.

      A few candidate directions, roughly in order of how much they'd
      actually change today's structure:
      1. Extract the audio-capture pipeline out of MelangeWindow into
         its own reusable component (an `audio_source.py`-style
         module/class) - this is close to a prerequisite for either of
         the two directions below, since the capture logic is
         currently baked directly into MelangeWindow's own methods
         with no seam to reuse it independently.
      2. Stay one app/repo, but make the main Butterchurn webview
         *optional* at startup - a launch flag or a first-run choice
         between "full visualizer" and "widgets only," where widgets-
         only skips webview.py's WebView entirely, starts just the
         (now-extracted) audio capture, and shows an aux-window
         coordinator shell instead of the main canvas. Directly answers
         "run them without Butterchurn running" while keeping
         everything in one codebase - probably pairs well with the
         separately-logged "coordinator window" idea above, which
         already assumed one shared app.
      3. A genuinely separate project/Flatpak for the aux windows -
         cleanest separation architecturally, but means the audio-
         capture logic and any shared visual/settings-popover
         infrastructure would need to be duplicated or factored into a
         shared library rather than just living in one repo - real
         ongoing maintenance cost (two release cycles, two Flatpak
         manifests) for a cleaner boundary. Worth weighing against #2
         actually solving the stated need (run without Butterchurn)
         without that cost.
      No direction chosen yet - this is a planning note, not a
      decision.
- [x] A fractal Butterchurn preset - requested, not yet built. A
      native Butterchurn (`.json`) preset (Butterchurn presets are
      HLSL/GLSL-ish shader expressions under the hood, per-pixel/per-
      vertex equations, not baked images) rendering something
      fractal - e.g. a Mandelbrot/Julia-set-style iterated escape-time
      shader, with iteration count/zoom/julia-constant driven off
      bass/mid/treb the way the existing baron/butterchurn-presets
      packs already do for their own effects - rather than an .milk
      file run through the converter, since a from-scratch preset
      doesn't need repairBadShader's workarounds or hit the converter
      compatibility issues noted elsewhere in this file (Paused
      section). Would live alongside the existing bundled packs
      (src/web, per the Building section of README) rather than
      needing any Python/GTK-side changes at all.
      Obsolete 2026-11-24: Butterchurn presets no longer apply; the
      bundled Cream of the Crop collection has a Fractal category (1,354
      presets).
- [ ] Slide-in sidebar for the Queue/Playlist - a panel that slides in
      over the visualizer (edge-anchored, like the on-canvas nav-arrow/
      favorite overlays) showing the current queue or loaded playlist,
      reorderable in place, instead of requiring the separate Presets
      browser dialog - so the up-next list stays visible without
      leaving fullscreen or interrupting the visualizer
- [ ] Experimental: togglable auxiliary visualizer windows - separate
      small windows (VU meter, X-Y/Lissajous oscilloscope scope, etc.)
      driven from the same real-time audio data as the main
      visualizer, each independently opened/closed rather than baked
      into the main canvas. Likely built on the existing Mirror
      Windows infrastructure (mirror_window.py, window.py) - a
      separate `Gtk.Window` per aux view - rather than a wholly new
      window-management path, though the content itself won't be a
      pixel mirror of the main canvas (each shows its own
      analysis/rendering of the audio, not what the main preset is
      drawing). Supersedes the old standalone "X-Y scope visualizer"
      idea - folds it in as one of several possible auxiliary window
      types instead of a one-off feature.

      First cut in progress: VU Meter, X-Y Scope, Spectrum, and
      Spectrogram (a pure-Python FFT, no numpy) aux_window.py windows,
      each toggled from a new "Visualizer Windows" menu. Per-window
      settings popover (color, bar count, decay, frequency labels,
      mirror-reflection-below), fullscreen toggle, and the same
      auto-hiding header/overlay-button style and drag-from-anywhere
      as the main window/mirror windows - the settings/fullscreen
      overlay buttons were briefly not matching that style (see Done
      once committed) because Gtk.MenuButton's CSS node name is
      "menubutton", not "button", so style.css's
      "button.nav-arrow-button" selector never matched it - switched
      to a plain Gtk.Button with the popover opened/closed by hand
      (manual `.set_parent()` + `.popup()`) to work around it.

      That workaround turned out to be the wrong fix: reported from
      real usage, the settings gear didn't open a popover at all.
      Reverted to Gtk.MenuButton (GTK's own purpose-built button-that-
      shows-a-popover widget, `set_popover()` instead of driving
      `Gtk.Popover.popup()`/`popdown()` by hand - the same widget the
      hamburger menu itself already uses successfully elsewhere in
      this app) and fixed the actual styling problem instead of
      routing around it: style.css's selectors widened from
      "button.nav-arrow-button" to plain ".nav-arrow-button" (no type
      qualifier), so they match a "menubutton" CSS node too. Not yet
      re-confirmed against the live report, since this environment
      has no GUI interaction capability to click it - the fullscreen
      button's placement (header.pack_end, same as MirrorWindow's own
      header fullscreen button) was also separately reported as not
      appearing in the aux window's top bar, but on inspection the
      code already does this identically to MirrorWindow; possibly a
      stale Flatpak build rather than a real gap - worth a clean
      `flatpak-builder --force-clean` rebuild before assuming
      otherwise.

      VU meter was also found reading yellow/red almost constantly -
      it drove off the instantaneous per-chunk sample peak rather than
      RMS, and loud/modern masters routinely have individual samples
      near full scale even when the track isn't objectively "hot".
      Switched to RMS (average power, like a real VU meter's
      ballistics) with an empirical VU_GAIN so normal material still
      uses the full visible range.

      VU Meter later given a Style choice (settings popover) on top of
      the original continuous bars: LED Segments (a fixed stack of
      individually lit/unlit blocks, same fixed green/yellow/red zone
      convention as the bars but by segment position rather than a
      continuous fill - segment count adjustable) and Needle (a
      classic analog dial gauge per channel, pivot at the bottom,
      needle sweeping a fixed angle range - tinted via the Color
      picker, now shown for VU Meter too, unlike the fixed-color bars/
      LEDs, since a real analog needle's color isn't the information
      the way the bars'/LEDs' zone colors are). A general Labels
      switch (renamed from "Frequency Labels", now shown for VU Meter
      too) adds L/R channel labels beneath each column in every style,
      plus tick marks on the needle gauge specifically.

      Spectrum/Spectrogram's low end also had many bars/rows reading
      identically - FFT_SIZE was 512 (~86Hz/bin), and the log-spaced
      bar/row boundaries below a few hundred Hz are narrower than one
      bin there, so several consecutive low bars ended up reading the
      exact same FFT bin. Bumped to 2048 (~21.5Hz/bin, ~46ms added
      buffering latency, imperceptible for a passive visualizer) -
      the classic STFT time/frequency trade-off, not a bug in the
      binning logic itself; a large enough window still won't fully
      resolve the very lowest handful of bars, since log spacing gets
      arbitrarily narrow near 20Hz.
- [ ] "DVD Bounce" aux window built - a fifth Visualizer Windows entry
      (aux_window.py). A chosen icon (defaults to the real DVD logo -
      see below; a settings-popover dropdown offers Tux, the app's own
      logo, and a few symbolic alternates - Star/Heart/Sun/Smiley/
      Wireless) bounces around the window, classic-DVD-screensaver
      style: reflects off each wall, and
      cycles to a new random color from a fixed palette on every wall
      hit (kept separate from continuous audio reactivity - a
      constant hue shift and a discrete per-bounce one would fight
      each other) - the actual iconic part of the reference, not just
      a moving shape. Size and speed both scale continuously with the
      live audio level (RMS, same VU-meter-style attack/decay as the
      VU Meter window) on top of that, plus a user Speed multiplier in
      its settings popover. Symbolic icons (the alternates, not the
      full-color app logo) are recolored to the current bounce color
      by loading the icon as a plain GdkPixbuf, then using it as a
      Cairo mask against a flat color fill (push_group/pop_group/mask,
      the same technique the mirror-reflection fade elsewhere in this
      file already uses) - GTK's own symbolic-icon recoloring is CSS-
      driven and doesn't apply to a bare pixbuf load. Runs its own
      independent ~60fps GLib timer (dvd_tick) rather than only
      redrawing when push_audio delivers a new audio chunk (every
      other aux window kind's approach) - needed since the icon has to
      keep moving smoothly through silence and between chunks, not
      just when new audio happens to arrive; cancelled alongside the
      existing hide_timer in on_close_request. Icon lookups are
      cached (icon name + current pixel size, since size is
      continuously audio-reactive) rather than hitting the icon
      theme/disk on every tick. Not yet confirmed against a live
      display - this environment has no GUI interaction capability
      (same limitation as everything else in this file marked that
      way), so the bounce physics, wall-collision math, and icon
      recoloring are reasoned through and compile-checked but not
      eyeballed running.

      The default "DVD Logo" choice is the real thing - Wikimedia
      Commons' File:DVD_logo.svg, tagged there as public domain
      (PD-textlogo: simple shapes/text, below copyright's threshold of
      originality), fetched from the URL the user gave directly and
      bundled into melange.gresource (src/dvd-logo.svg,
      melange.gresource.xml) rather than the real trademarked artwork
      being reproduced by hand. Commons separately flags it as
      possibly trademark-protected regardless of copyright status -
      noted for awareness, not a blocker for a nostalgic screensaver
      parody use like this one, and the user's call to make as project
      owner. Loaded via GdkPixbuf.Pixbuf.new_from_resource_at_scale at
      its own aspect ratio (~2.27:1, not stretched into the square
      bounce bbox) and recolored via the same push_group/mask
      technique as the symbolic icon choices, since the source path is
      a plain black fill on transparent - falls back to an original
      hand-drawn "DVD" wordmark plate (Cairo text, not image-based) if
      resource loading ever fails (e.g. gdk-pixbuf's SVG loader/
      librsvg missing at runtime), so the window still shows something
      recognizable either way. A Tux option was also added the same
      way - given a URL to Wikipedia's File:Tux.svg, fetched Larry
      Ewing's real, original artwork (freely licensed - credited in
      README's Credits section per its usual terms) and bundled it
      (src/tux.svg) the same way as the DVD logo. Genuinely full-color
      (confirmed via its own SVG fill attributes: black, off-white,
      several yellow/orange shades), so shown as-is rather than
      recolored, unlike the DVD wordmark - the same treatment already
      given the full-color app-logo option. Falls back to an original,
      simplified Cairo-drawn penguin doodle (not a reproduction of
      Ewing's specific linework) if the bundled resource ever fails to
      load.

      Also given a settings-popover Size (base icon size, replacing
      the previously-hardcoded DVD_BASE_SIZE) and Audio Reactivity
      (a single multiplier scaling how strongly the continuous level-
      driven size/speed effects react, generalizing what were
      previously hardcoded 0.35/1.5 factors) slider, plus beat
      reactivity: a React to Beats switch and Beat Sensitivity slider
      driving a separate, snappier size pop layered on top of the
      continuous level-based scaling (dvd_tick) - detects a beat as a
      sudden jump in instantaneous level *above its own recent rolling
      average* (a ~1s history at the tick rate), not just "loud right
      now" (level, VU-ballistics-style, stays high throughout a
      sustained loud passage with no discrete beats in that sense). A
      self-contained Python-side detector, same idea as the app's own
      Energy Threshold beat mode (docs/beat-detection.md) but not
      reusing it directly - that one runs JS-side off a different tap
      of the audio graph, with no existing path forwarding its
      detections to aux windows at all.
- [ ] One more aux window idea raised, not yet built: a circular/
      radial spectrogram - same waterfall data as the rectangular
      Spectrogram, but frequency as radius and time as angle around a
      circle instead of x/y axes (Cairo `arc`-based wedge segments
      instead of rectangles - render cost per frame needs checking, an
      arc fill is pricier than a plain rectangle and there could be
      many more of them at usable resolution).
- [ ] Requested batch of further aux window work, one at a time, each
      committed on its own once done:
      1. Peak Meter - built, see below. A hardware-style peak meter distinct from the
         existing VU Meter: instantaneous per-channel peak (not RMS)
         with a peak-hold indicator (a thin line that jumps to a new
         peak instantly and decays back down slowly on its own timer,
         separate from the bar's own fast-attack/slow-release
         ballistics) and a dBFS scale, since peak and VU-style average
         loudness are genuinely different readings professionals
         watch for different reasons (peak for clipping headroom, VU
         for perceived loudness) - not just a reskin of the VU Meter.
      2. Oscilloscope - built, see below. A time-domain waveform
         (amplitude vs time, both channels), distinct from the
         existing X-Y Scope (which plots L against R, not either
         channel against time).
      3. Vector Scope - built, see below. A proper phase-correlation
         "goniometer" style display (traditionally rotated 45° from a
         plain L/R X-Y plot, so mono material draws a vertical line
         and out-of-phase material spreads horizontally), with
         intensity/persistence trails, M/S axis labels, and a phase
         correlation reading - a more information-dense relative of
         the existing X-Y Scope, not a duplicate of it.
      4. 3D Terrain Map Spectrogram - built, see below. The existing
         Spectrogram's waterfall data (magnitude per frequency bin per
         time column) rendered as an oblique pseudo-3D ridge-line
         terrain (height = magnitude) instead of the existing flat 2D
         heatmap - a new aux window kind, not a mode of the existing
         Spectrogram.
      5. A vertical-orientation setting for the existing (rectangular)
         Spectrogram - built, see below.
      6. Pipes - built, see below. A "3D Pipes"-screensaver-style aux
         window: a handful of colored tubes turning corners and
         filling the window on a simple grid-walk, not audio-analysis-
         driven the way the others are - live audio just modulates
         pipe speed/spawn rate, for consistency with the rest of this
         feature rather than because the reference screensaver itself
         reacts to anything.

      Batch complete - all six items above are now built.

      A few follow-up fixes/polish from live testing after the batch
      landed: Peak Meter/Oscilloscope/Vector Scope/Pipes windows
      weren't opening at all - build_settings_popover() was called
      partway through AuxVisualizerWindow.__init__, before those four
      kinds' own settings state was actually assigned further down in
      the same method, so opening one raised an AttributeError mid-
      construction with nothing catching it (the toggle action's state
      still flipped "on", but the window itself never got created) -
      fixed by deferring the popover build to the true end of
      __init__. Separately, launching Melange was sometimes presenting
      a leftover aux/mirror window instead of the main one -
      do_activate() (main.py) used get_active_window(), which returns
      whichever of the application's windows last had focus, not
      necessarily the real main window; fixed by tracking the main
      window explicitly as self.main_window instead. The Oscilloscope
      also had its R channel drawn at reduced opacity relative to L (a
      deliberate but unrequested stylistic choice) - reported as
      looking wrong, so both are now full opacity. Vector Scope
      gained a Dot Size setting (previously a hardcoded 1.2px).
      Terrain and Pipes' default window size was bumped from 360x220
      to 520x360 - a rotatable 3D view reads as a cramped sliver at
      the smaller size.

      A real, serious bug then turned up in Terrain from live testing
      ("I only see grey" / "does not work"): `render_terrain_surface`
      called `cr.move_to(*points[0])`, splatting a 3-element
      `(screen_x, screen_y, depth)` tuple (project_3d_point's return
      value) into a Cairo method that only accepts 2 args - a
      TypeError on every real frame once any row data existed at all.
      Missed entirely by the earlier direct-construction test (see
      above) because that test never fed real audio/FFT data, so
      terrain_rows stayed empty and this code path never actually ran;
      only caught by re-running that same test with fabricated row
      data force-appended, which is what turned up the traceback.
      GTK/PyGObject swallows an exception raised inside a
      Gtk.DrawingArea's draw_func rather than crashing the app, which
      is why the window still opened - it just never painted anything
      but its own initial dark background fill and (per the report) a
      generic gray fallback where the widget's own snapshot should
      have been. Fixed (`cr.move_to(points[0][0], points[0][1])`, both
      occurrences) and re-verified against real fabricated row data
      through the actual rendering path this time - confirmed varied,
      real gradient-colored output (317 distinct sampled colors, not a
      flat fill) rather than just "no exception was raised."

      Also while addressing this: Spectrogram gained selectable Low/
      Color and High Color settings (gradient_color, a plain 2-stop
      linear interpolation) replacing the previous fixed 4-stop
      black-blue-green-yellow-red thermal colormap (heatmap_color,
      removed - fully superseded, not left as dead code). Terrain's
      ridges are now colored by that row's own average loudness
      through the same two-stop gradient (its own separate Low/High
      Color pair) rather than one flat Color tint across the whole
      terrain regardless of how loud any part of it was - a real
      elevation-map-style visualization now, not just a colored
      wireframe.

      Pipes given three more audio-triggered effects, on request:
      tube width now pulses with each pipe's own band's live level
      (Pulse Tube Width switch - a second, more continuous
      reinforcement of the per-band reactivity on top of speed);
      React to Beats (same rolling-average energy-jump detector as DVD
      Bounce's own, kept separate/self-contained) spawns one bonus
      pipe beyond pipes_max_pipes right on a detected hit, fading back
      to the normal count as it eventually dies out; and slow ambient
      Auto-Rotate (adjustable Rotation Speed) continuously turns the
      camera on its own, pausing cleanly while a manual rotate drag is
      in progress and resuming from wherever that drag left it
      afterward, rather than fighting the drag or snapping back.

      DVD Bounce's icon was reported expanding from its top-left
      corner instead of its center as it pulsed with level/beats -
      dvd_x/dvd_y are the bounding box's corner (what the collision
      math and every draw function already treat them as), so growing
      dvd_size alone visibly grew the box from that corner. Fixed by
      shifting the corner by half of whatever the size just changed by
      on every resize, keeping the box's center fixed across it - a
      purely cosmetic correction, doesn't touch movement or bouncing.

      X-Y Scope given the same Labels toggle every other scope-family
      kind already has, on request - faint crosshair axis lines plus
      L/R labels (L horizontal, R vertical, matching how
      self.left[i]/self.right[i] are actually plotted), shown even
      before any real audio has arrived rather than only once a trace
      exists, unlike the trace itself.

      Two more Terrain reports from live use: drag-to-rotate felt
      reversed (dragging right visibly rotated the opposite way from
      the usual "grab the surface and drag it the way you want it to
      turn" expectation) - negated on_terrain_drag_update's azimuth
      mapping (and on_pipes_drag_update's identical one, same fix,
      same bug). And at some camera angles the outline of a quiet
      (low-level) ridge was hard to distinguish from the near-black
      background - added `ensure_min_brightness`, which scales a color
      up toward white (preserving hue, not a flat per-channel clamp -
      that would erase it) if it's darker than a floor, applied to the
      ridge-line stroke specifically (not the filled body underneath,
      which is left free to read as naturally dark/quiet) so the
      outline always stays visible as a distinct line regardless of
      the chosen Low Color or how quiet that row was.

      A third report ("3d spectrogram colors do not work it is only
      green") not yet resolved - direct testing (both the actual
      gradient_color math against the real default Low/High colors,
      and a real fabricated-data render through render_terrain_surface
      itself, see above) turned up no code path that could produce
      green from the current blue-to-orange defaults, so the cause
      isn't understood yet. Asked the user for a screenshot rather
      than keep guessing blind - this environment has no way to see
      the running app itself.

      Pipes reported as not really reacting to frequencies despite the
      per-band work above - the likely real cause, found on review:
      magnitude_in_band uses the same fixed-reference scale as
      bars_from_magnitudes (calibrated for a full-scale sine's peak-
      bin magnitude) for every band equally, but real music's spectral
      energy rolls off heavily with frequency - a 1000-4000Hz or
      4000-16000Hz bin's raw magnitude sits far below a 20-250Hz one's
      for most tracks. Without compensation, 3 of 4 pipes (everything
      but the bass one) rarely see a high enough band_level to look
      like they're reacting at all - not a formula bug in how
      band_level then drives speed/turning, but the level itself
      almost never getting there for non-bass bands. Fixed with
      PIPES_BAND_GAINS (1.0/1.6/2.8/4.5, same index as PIPES_BANDS) -
      a per-band multiplier compensating for that roll-off, applied in
      update_pipes_band_levels before the ballistics/clamp.

      Also strengthened the reaction itself while addressing this:
      speed's own band_level multiplier raised (1.2 -> 2.5), tube-
      width's pulse raised (0.8 -> 1.5), and turn probability
      (step_pipe, previously a flat 0.25 for every pipe regardless of
      audio) is now itself band_level-driven (0.15 base, up to +0.5 at
      full level and Reactivity) - a pipe visibly changing direction
      more often is a much more perceptible cue at a glance than
      "gliding slightly faster," on top of the two that already
      existed.

      Given a Tube Width settings slider (previously a hardcoded
      constant) and per-band Color pickers (Bass/Low Mid/High Mid/
      Treble, previously PIPES_BAND_COLOR_HEXES was fixed) on request -
      spawn_pipe now reads pipes_band_colors (settings-backed) instead
      of parsing the fixed hex list directly; changing a color only
      affects pipes spawned after that point, same as every other per-
      pipe property.

      Peak Meter built first: instantaneous per-channel |sample| peak
      (no VU_GAIN, unlike the VU Meter - a peak meter exists to show
      real headroom against 0dBFS, and artificially inflating that
      would defeat the point), decayed the same fast-attack/slow-
      release way as the VU Meter's own bars (shared Decay setting).
      Displayed on a proper -60..0 dBFS log scale (db_frac) rather
      than linear - most of a track's dynamic range lives in the top
      ~20dB, which linear would crush into a sliver - with its own
      red-zone threshold (>-3dB) tighter than the VU Meter's, since a
      peak meter's red means "near clipping", not "loud". A peak-hold
      marker (a thin line, separate from the bar's own fill) jumps to
      a new peak instantly and lingers for a settings-adjustable Peak
      Hold Time before falling back down at a fixed rate, never below
      the live reading - the classic hardware behavior, so a brief
      transient stays readable past the very next frame. Labels
      (shared switch/row with VU Meter, generalized from "Frequency
      Labels" to "Labels") shows a dB scale down the left edge plus
      L/R channel labels, same as VU Meter's L/R labels.

      Two more things fixed/added alongside this, from live testing
      feedback: a Background Color setting for DVD Bounce (previously
      a hardcoded dark gray), and a real bug in the settings popover
      itself - clicking outside it was reported to not close it,
      despite Gtk.Popover's own default autohide=True (no code was
      found disabling it, and every other Popover already in this
      codebase - including this exact settings popover once it was
      switched to Gtk.MenuButton, see the earlier "settings gear
      doesn't open" fix above - relies on that same default). Rather
      than leave that unresolved on faith in a default that wasn't
      visibly working, added an explicit belt-and-suspenders fallback:
      a CAPTURE-phase Gtk.GestureClick on the whole aux window that
      pops the settings popover down on any press, without claiming
      the event sequence - so a click that lands on the settings
      button or the popover's own content never reaches this handler
      at all (each owns its own hit region), and everything else
      (drag-to-move, header buttons, the popover's own controls)
      keeps working exactly as before.

      Oscilloscope built second: a real triggered scope, not just a
      naive "plot the last N samples" scroll - a rolling 4096-sample
      buffer per channel (push_audio appends into it, replacing
      self.left/self.right's own "latest chunk only, wholesale-
      replaced" approach that every other kind still uses) is searched
      each frame for a rising zero-crossing near its start
      (find_scope_trigger_index), and the display window is drawn
      starting there. Without that, the fixed-size window plotted
      every frame would slide/jitter left-right randomly, since
      successive audio chunks land at an arbitrary phase relative to
      whatever's being displayed - triggering on the same point in the
      waveform's own cycle each time is what makes a real hardware
      scope's display look "locked" instead of swimming. A Trigger
      switch turns this off (falls back to just the most recent
      window, useful for looking at noise/silence where there's no
      clean crossing to lock onto), and a Time Base slider controls
      how many samples (256 up to half the rolling buffer) are shown
      at once - smaller reads as more zoomed-in/higher frequency
      resolution, larger shows more waveform cycles at once. Two
      channels stacked (L above R, R at reduced opacity, both sharing
      the Color setting) rather than overlaid in one plot, matching
      how the VU Meter/Peak Meter already lay out two channels side by
      side.

      Vector Scope built third: draws in rotated Mid/Side space
      (mid = (L+R)/sqrt(2) on the vertical axis, side = (L-R)/sqrt(2)
      on the horizontal) rather than plain L/R like the existing X-Y
      Scope - mono material collapses to a vertical line (side is
      always 0), fully out-of-phase material to a horizontal one (mid
      is always 0), the standard goniometer reading. Real
      phosphor-style persistence, not just a differently-rotated X-Y
      Scope: an offscreen `cairo.ImageSurface` (vector_surface,
      recreated whenever the drawing area's size changes) accumulates
      across frames - GTK's own draw_func gives a fresh render target
      every call with no memory of the last frame's pixels, so this is
      managed by hand. Each frame, instead of clearing to the
      background, the existing trail is partially overpainted with the
      background color at a low alpha (1 - Persistence, a settings
      slider using the same "higher = slower decay" convention as
      Decay elsewhere in this file) before the new sample points are
      drawn on top - old points fade out over several frames rather
      than vanishing instantly, giving the display density/shape
      instead of a single flickering dot. Drawn as a scatter of small
      dots (not connected line segments the way the X-Y Scope's
      Lissajous trace is) - a goniometer's cloud shape is the
      information, not a path through it. Axis lines/labels and a
      numeric phase-correlation reading (stereo_correlation - Pearson
      correlation of L and R, +1 mono, 0 wide stereo, -1 out of phase
      and a real mono-compatibility risk if sustained) are drawn fresh
      onto the visible frame every time rather than baked into the
      fading trail surface, since they're fixed reference marks, not
      part of the signal being displayed.

      3D Terrain Spectrogram built fourth, on request also given
      drag-to-rotate (azimuth from left/right drag, elevation from
      up/down drag, clamped to -10°..85° so the camera can't flip
      upside-down or go perfectly top-down and look degenerate) -
      the one aux window kind that spends its canvas drag gesture on
      camera rotation instead of the drag-from-anywhere window-move
      every other aux window kind has (still movable via its header
      bar, GTK's native CSD behavior, just not from the canvas). A
      Reset View button in its settings returns to the default 3/4
      oblique angle.

      Same underlying waterfall data as the flat Spectrogram (FFT
      magnitude per frequency bin per time row, via
      bars_from_magnitudes), reused as a row count (TERRAIN_ROWS = 36,
      well under the flat Spectrogram's 200 - a rotatable terrain
      reads fine with far fewer ridge lines, and it's one more
      deliberate perf margin on top of the one below) rather than
      pixel columns. Projected through a simple oblique/orthographic
      rotation (project_terrain_point - azimuth around the height
      axis, then an elevation tilt; no perspective divide, the same
      family of technique classic ridgeline/mountain-range waterfall
      displays use, and far cheaper per point than true perspective
      would be) and rendered as filled, mostly-opaque ridge silhouettes
      (not a wireframe) sorted back-to-front by rotated depth each
      time (render_terrain_surface) - a real, if approximate,
      painter's-algorithm occlusion that looks correct at any camera
      angle, using the same "big filled shape under a ridge line, not
      a path along it" idea classic ridgeline plots use, just
      rotatable here instead of flat.

      Built specifically to avoid repeating the flat Spectrogram's own
      **PERF** issue logged above (redrawing its *entire* history on
      every audio-chunk-driven frame, not just when a new column
      actually arrives) rather than fixing that after the fact:
      terrain_surface is a cached offscreen render, and the expensive
      part (re-project every point, re-sort, re-fill/stroke every row)
      only actually reruns when terrain_dirty is set - a new row
      arriving, a rotation drag, or a settings change (Ridge Points,
      Color) - not on every one of the far-more-frequent
      audio-chunk-driven redraw requests. draw_terrain itself just
      blits that cached surface every time, which is cheap regardless
      of how often it's called.

      A Vertical Orientation setting was then added to the existing
      flat Spectrogram fifth - a settings switch swapping which axis
      carries time versus frequency (render_spectrogram/
      draw_spectrogram_labels both branch on spectrogram_vertical).
      Off (default) is the original behavior unchanged: time left-to-
      right, frequency bottom-to-top, newest column at the right edge.
      On: time top-to-bottom, frequency left-to-right (low frequency
      at the left, same reading direction the Spectrum bars already
      use), newest row at the top scrolling downward - the usual
      convention vertically-oriented waterfalls use elsewhere (SDR
      receiver software, etc.), rather than an arbitrary choice.

      Pipes built sixth and last, closing out this batch. A small
      cubic grid (PIPES_GRID_SIZE = 8) each pipe occupies one cell of
      at a time, moving to an adjacent empty cell every grid-step
      (mostly continuing straight, occasionally turning to one of the
      4 perpendicular directions - never reversing straight back the
      way it came, which would read as backtracking rather than a pipe
      growing) - a dead end (every neighbor occupied or out of bounds)
      kills that pipe, and pipes_max_pipes (settings-adjustable) are
      kept active at all times by spawning fresh ones at random empty
      cells as needed. Segments are never removed once laid, including
      from pipes that have since died - the grid stays filled until
      enough of it (PIPES_RESET_FRACTION = 60%) is occupied, at which
      point everything clears and starts over, the same periodic
      "reset and start fresh" behavior the reference screensaver has.
      Reuses the oblique 3D projection built for the Terrain window
      (project_terrain_point generalized to project_3d_point, taking
      azimuth/elevation as explicit parameters rather than reading a
      single shared self.azimuth/elevation, since Terrain and Pipes
      windows can both be open at once, each with its own camera) and
      the same drag-to-rotate camera control, requested for "the 3d
      ones" - like Terrain, Pipes spends its canvas drag gesture on
      rotation rather than window-move, with a Reset View settings
      button to return to the default angle. Unlike Terrain, there's
      no render-caching here (no terrain_surface/terrain_dirty
      equivalent) - Pipes redraws every ~16ms via its own independent
      GLib timer regardless (same reasoning DVD Bounce's own timer
      already established: it has to keep moving smoothly through
      silence and between audio chunks, not just when audio happens to
      arrive), and unlike the flat Spectrogram's history, total
      segment count here is naturally bounded by the small grid
      volume (512 cells at the default size) rather than an
      independently-growing buffer, so redrawing fresh every tick was
      judged cheap enough not to need the same caching treatment.
      Live audio originally modulated grid-step speed only (one shared
      broadband level, VU-style decayed RMS) - since upgraded (see
      below) to a real per-pipe frequency split, so this no longer
      applies as written; kept for the history.

      Pipes later given per-pipe frequency-band reactivity, on
      request: each pipe is assigned one of four bands
      (PIPES_BANDS - Bass/Low Mid/High Mid/Treble, 20-250/250-1000/
      1000-4000/4000-16000Hz) at spawn, cycled rather than randomly
      picked so a handful of pipes spread evenly across the spectrum
      instead of clustering, and colored to match
      (PIPES_BAND_COLOR_HEXES, same index) so the effect is actually
      visible, not just a hidden behavioral difference. Needed a real
      structural change, not just a new formula: pipes_tick used one
      shared step_timer/speed for every pipe, so each pipe now carries
      its own step_timer and steps independently at a speed driven by
      its own band's level (update_pipes_band_levels - a small,
      throttled FFT, same rolling spectrum_buffer/Hann-window/fft()
      machinery as Spectrum/Spectrogram/Terrain, feeding
      magnitude_in_band, a generalization of bars_from_magnitudes to
      an arbitrary Hz range instead of one of its own log-spaced
      bars). Also given a fade-out transition on reset (automatic or
      the settings Reset button), on request: the batch about to be
      cleared is kept as pipes_fading_segments and drawn alongside the
      new batch at a linearly-decaying alpha (Fade Time,
      settings-adjustable) instead of vanishing instantly, expiring
      once fully faded rather than continuing to be
      projected/sorted/drawn for nothing; a Fade Old Segments switch
      turns this off entirely (reverts to the original instant clear).
- [ ] **BUG**: some of the aux visualizer windows above (VU Meter/X-Y
      Scope/Spectrum/Spectrogram) reportedly don't react to audio in
      some cases - not yet reproduced or root-caused in this
      environment (no real speaker/mic loop to confirm against).
      Worth checking: whether it's every window of a given kind or
      only some sessions/some audio sources; whether it's specific to
      one kind (e.g. Spectrum/Spectrogram need a full FFT_SIZE-sample
      rolling buffer before their first real frame -
      aux_window.py's `push_audio`/`update_spectrum_levels`/
      `update_spectrogram_columns` - so a very short burst of audio
      might never fill it) or affects all of them equally (which would
      point at the shared forwarding path instead -
      `forward_audio_to_aux_windows`/`on_audio_sample` in window.py);
      and whether it only affects windows opened *after* audio
      playback already started, versus ones open from the start.
- [ ] Figure out why some visualizers don't seem to react to music -
      requested, not yet investigated. Not yet clarified whether this
      means the aux visualizer windows (in which case it's the same
      report as the BUG entry directly above - merge into it) or
      specific Butterchurn/baron presets in the main view. If presets:
      worth separating "preset is genuinely low-reactivity by design"
      (some MilkDrop presets lean mostly on time-based motion and
      barely use bass/mid/treb) from "preset should react but gets
      no/weak audio" - e.g. a preset that only keys off a band that's
      near-silent at the current Sensitivity gain, or one whose
      converted equations/shaders lost their audio terms (the
      milkdrop-preset-converter issues under Paused below). A quick
      way to tell the two apart: note the names of the presets that
      look dead, check their JSON for bass/mid/treb (and *_att) usage,
      and compare against how the same .milk behaves in projectM or
      MilkDrop itself.
- [ ] MPRIS "now playing" integration - pull actual track/artist from whatever's playing (Spotify, etc.) via D-Bus instead of just the preset name; also enables auto-advancing the preset on track change
- [ ] Recording/export - save the visualizer output as a video clip, or grab a screenshot of a good moment
- [ ] MIDI controller support - map physical knobs/pads to sensitivity, blend time, next/prev preset
- [ ] D-Bus remote control - expose next/prev/lock/shuffle over D-Bus for external tools (Stream Deck, macros, scripts) to drive without focus
- [ ] System tray / background mode - stay running and controllable when the window is closed/unfocused
- [x] Native rendering via libprojectM instead of Butterchurn/WebKitGTK -
      the big lever for memory, not an incremental one: WebKitGTK's
      multi-process browser-engine architecture (UI + network +
      web-content processes) is the dominant remaining memory cost
      (~500-650MB baseline for one window, even after the WebKit
      settings/persistence trimming and audio-path fixes below), and
      no amount of settings-tuning removes that - it's the cost of
      embedding a full browser to host one WebGL canvas. `libprojectM`
      is a native C++ implementation of the actual MilkDrop rendering
      algorithm; rendering into a `Gtk.GLArea` instead would eliminate
      WebKitGTK entirely (no browser engine, no JS engine, no
      multi-process overhead), let audio feed the renderer directly via
      projectM's PCM API (no JSON/base64/evaluate_javascript bridge at
      all - this would also make the "reduce audio-bridge overhead"
      item above moot rather than solved), and load real `.milk`
      presets natively - incidentally resolving the paused MilkDrop
      converter compatibility problem too, since there'd be no
      conversion step. The real cost: this is a full rewrite of the
      rendering/audio/preset layer, not a patch - it means losing the
      curated Butterchurn/baron JS preset packs (switching to a native
      MilkDrop preset collection instead) and re-implementing or
      dropping most of what's JS-side today (beat/drop detection, the
      preset queue's JS half, the shader-repair hacks), plus writing a
      ctypes/GObject wrapper around libprojectM's C API since no
      official Python binding exists. Realistically multi-day work -
      worth doing if memory footprint and native .milk compatibility
      are worth that trade-off, not something to start speculatively.
      **Now requested** ("reimplement with projectm") - no longer
      speculative. Not yet decided: whether projectM replaces
      Butterchurn outright or ships alongside it as a selectable
      backend for a transition period (keeps the curated JS packs
      usable while native preset coverage catches up), and how much of
      the JS-side feature set (beat/drop detection, preset queue,
      favorites keyed on Butterchurn preset names) gets ported versus
      dropped. Also relevant to the "some visualizers don't react to
      music" item above - native .milk rendering removes the converter
      as a possible cause.
      Done 2026-11-24: Stage 1 (experimental switch), Stage 2 (preset
      logic in Python, full collection, folder browser) and the remove-
      butterchurn branch (projectM only; WebKit, the web layer and the
      audio bridge removed). See docs/projectm-exploration.md.

## Paused

- [x] MilkDrop (.milk) preset converter compatibility - `repairBadShader()` fixes the
      most common converter bug (see `docs/milkdrop-preset-converter-shader-bug.md`),
      but some presets still fail or hang the converter itself. Put on
      hold in favor of feature work; possible future direction is a
      projectM-based foundation instead of `milkdrop-preset-converter`.
      Obsolete 2026-11-24: projectM loads .milk presets natively; no
      converter.
- [x] Beat detection (Energy Threshold + Tempo Tracking modes, plus
      drop detection) - **experimental, partially implemented**. Built
      and unit-tested against synthetic signals only (see
      docs/beat-detection.md, now marked experimental there and in the
      Preferences UI itself) - never validated against real, varied
      music through the actual live pipeline. Real usage already
      surfaced two bugs synthetic testing missed (tempo mode firing on
      almost every frame; an octave error), so there's good reason to
      expect more tuning is needed before this is trustworthy. Picking
      this back up means listening across real tracks/genres and
      tuning from there, not just re-running the synthetic tests.
      Replaced 2026-11-24: Beat-Driven Cycle now uses projectM's own
      beat detection (hard cuts) with Beat Threshold and Minimum Time
      Between Cuts; the experimental JS detectors and drop detection
      were removed with Butterchurn.

## Done

- [x] Removed Butterchurn and WebKitGTK - projectM is now Melange's
      only renderer (remove-butterchurn branch, 2026-11-24). Removed: the
      WebView and src/webview.py (incl. its local HTTP server), the whole
      src/web layer (Butterchurn, preset packs, Vite build, ~5,900
      vendored node_modules files), the base64/evaluate_javascript audio
      bridge, the page-message protocol, the renderer switch and the
      Experimental preferences page. Microphone input moved from the
      page's getUserMedia to the GStreamer pipeline (pipewiresrc on the
      default source). Settings now drive projectM: Mesh Size, Framerate
      cap, Render Resolution Scale, Sensitivity; Beat-Driven Cycle uses
      projectM's beat cuts (Beat Threshold, Minimum Time Between Cuts);
      Anti-Aliasing removed. Favorites/playlists are projectm-*.json;
      the old Butterchurn favorites.json/playlists.json are left on disk
      untouched. Installed app: ~36 MB. Headless end-to-end test (21/21,
      isolated config): startup, nav, queue, favorites, drop, render
      scale, framerate cap, beat cuts + lock, transparency, mirror,
      microphone/None sources; ~26% of one core and ~195 MB RSS in one
      process (was ~56% and ~700 MB across three).

- [x] Fixed a second round of memory leaks, found by a soak test:
      presets cycling every 2s, 8 aux windows + a mirror open, a
      spectrogram + a mirror window opened/closed every 10s, pink
      noise into a temporary null sink, tracemalloc on. Run headless
      (`mutter --headless --no-x11 --virtual-monitor 1920x1080
      --wayland-display <name>`, then `env -u DISPLAY
      WAYLAND_DISPLAY=<name> flatpak run --env=GDK_BACKEND=wayland
      ...`) - running it on the real desktop put ~10 jumping windows
      on screen.
      1. Audio chunk backlog (window.py on_audio_sample): every chunk
         got its own GLib.idle_add, and idle callbacks run at the
         lowest priority - with aux windows redrawing they barely ran,
         ~49MB piled up in 5 minutes and the visualizer got stale
         audio. Now chunks go into one buffer capped at 0.25s
         (MAX_PENDING_AUDIO_BYTES, oldest whole frames dropped), with
         at most one flush_pending_audio queued, at PRIORITY_DEFAULT.
      2. Closed aux/mirror windows were never freed. Child widgets and
         controllers held callbacks bound to the window's methods,
         a loop through GTK's C side that Python's GC can't see.
         destroy_and_dispose() (both files) now destroys, removes the
         window's own controllers and win.* actions, run_dispose()s,
         then clears the window's __dict__. It must be scheduled at
         PRIORITY_DEFAULT: as a plain idle callback it was starved by
         aux window redraws and never ran (same cause as 1). Mirror
         windows also cancel hide_timer/opacity_fade_timer on close.
      Result (4-minute soak, same load): Python RSS 198 -> 213MB and
      flat from 90s on (was 244 -> 324MB and climbing), object count
      flat, 0 closed windows alive (was every one), audio backlog gone
      from the tracemalloc diff. Separately confirmed 0-1 audio
      evaluate_javascript calls in flight at any time (2800 sent over
      2 minutes), and that the pipes visualizer's segment list is
      bounded (grid reset at PIPES_RESET_FRACTION).

- [x] Fixed memory leaks from leaving the app open a long time
      (reported: memory seemed to grow over a long session).
      1. The hidden F12 debug overlay (`debug()` in main.js) did
         `textContent += msg` forever - never trimmed, and re-copied
         the whole log on every message. With QUEUE: (whole queue
         JSON every cycle step) and BEAT_DETECTED (every beat) that
         grew without bound. Now capped at the last 500 lines, each
         cut to 1000 chars; Python still gets every message. Measured
         under ~20 x 3KB messages/sec for 3 minutes: the old build's
         WebKitWebProcess went 420 -> 627MB and kept climbing, the
         fixed build levelled off around 370MB.
      2. Picking Microphone opened a new getUserMedia stream each time
         without ever stopping the previous one's tracks. Any source
         switch now stops and disconnects it (`stopMicStream`).
      3. `bus.add_signal_watch()` in start_system_audio was never
         paired with `remove_signal_watch()`, so every stop/restart
         (device switch) left the old bus watch behind. Both paths
         now go through `teardown_gst_pipeline()` (window.py).
      Also fixed a race found while testing: switching away from
      Microphone before its getUserMedia resolved let the late stream
      leak and hijack the newer source choice. setAudioSource now
      takes a ticket per call and discards stale streams.

- [x] Per-row "add to playlist" button (bookmark-new-symbolic) next to
      the existing favorite-star/add-to-queue buttons on every row in
      the Presets and Favorites tabs (they share one row-rendering
      function, `build_preset_search_list`, so both got it for free).
      Previously the only way to get a specific preset into a saved
      playlist was to build/reorder the whole queue first and then
      "Save Current Queue as Playlist…" - this adds it straight to an
      existing playlist (or a brand-new one) in one click, the same
      way the star adds straight to favorites. Clicking it opens a
      small ad-hoc `Gtk.Popover` (built fresh each click, not a cached
      `Gio.Menu`, since which playlists exist can change between
      clicks) listing every saved playlist plus a "New Playlist…" row;
      picking an existing one that already contains the preset is a
      no-op with a toast rather than a duplicate entry.
      `playlists.json`'s existing shape (`{"name", "presets"}` per
      playlist) needed no changes - this is just a second way to
      mutate the same `presets` list `save_playlist_clicked` already
      writes, reusing `save_playlists`/`refresh_playlists_list`
      directly. `refresh_playlists_list` picked up one real bug: it
      unconditionally touched `self.playlists_group`, which only
      exists once the Playlists dialog has been opened at least once -
      fine for its previous callers (all inside that dialog already),
      but this button can now trigger it before that dialog has ever
      been built, which would have crashed with an `AttributeError`.
      Fixed with an early return when `self.playlists_dialog is None`.
      Verified end-to-end via a temporary debug action added to a real
      running instance (via D-Bus) and removed before committing:
      exercised creating a brand-new playlist from a preset, adding a
      second preset into that same existing playlist, and re-adding a
      preset already in it (confirmed genuinely a no-op - the playlist
      stayed at 2 presets, not 3) - both with the Playlists dialog
      never opened yet and with it already open (the
      previously-unguarded refresh path), all against real
      `playlists.json` contents on disk, no tracebacks either time.
      Not independently verified by hand: actually clicking the new
      button and seeing the popover itself (no GUI interaction
      capability in this environment).
- [x] Reorganized the hamburger menu: "_Browse Presets…" and
      "_Queue…" (previously two flat items) are now a "Presets"
      submenu containing Browse Presets…/Favorites…/Queue…/
      Playlists…, matching the existing "Mirror Windows" submenu
      pattern (window.ui). Added `win.show-favorites` and
      `win.show-playlists` `Gio.SimpleAction`s (window.py) so those
      two - previously only reachable from inside the preset browser
      or Queue tab - get their own menu entries and, matching the
      other browser tabs, shortcuts-dialog rows. Fixed
      `show_playlists_clicked`'s signature (`self, button` ->
      `self, action, param`) since it's now a GAction handler too,
      not just a `Gtk.Button` "clicked" callback, and switched the
      Queue tab's Playlists button to `action_name="win.show-playlists"`
      instead of a manual `.connect`.

      Consolidating two flat items into one submenu shifts every
      later item in that menu section down by one, so the hardcoded
      `mirror_windows_submenu = section2.get_item_link(5, ...)` index
      in `window.py`'s `__init__` had to move to `4` - missing this
      would crash at startup, since `get_item_link` on the wrong
      index either returns `None` (making the very next line, the
      open-mirrors-section lookup, raise `AttributeError`) or the
      wrong submenu (making `rebuild_mirror_windows_menu` corrupt an
      unrelated menu). Verified via a full rebuild + relaunch: app
      starts with no errors, `org.gtk.Actions.List` on the primary
      window shows `show-favorites`/`show-playlists` registered, and
      D-Bus `Activate` calls for `browse-presets`, `show-favorites`,
      `show-playlists`, `new-mirror-window`, `present-mirror`, and
      `close-all-mirrors` all round-tripped cleanly with no
      tracebacks in the log - confirming the Mirror Windows submenu
      (and its now-shifted index) still resolves and rebuilds
      correctly.
- [x] Window title reflects a loaded playlist (`Melange (Playlist
      Name) - "preset name"`), plus a way to unload one - an
      "Unload Playlist" button (media-eject-symbolic) next to Loop/
      Shuffle/Playlists in the Queue tab's control row.
      `current_playlist_name` (window.py) is set on load and cleared
      on unload; `build_window_title` composes the full title from it
      plus `current_preset_name`, called from both the existing
      PRESET_NAME handler and the two playlist load/unload paths so
      the title stays correct regardless of which one last changed.
      Unloading only clears the name association and title - the
      queue's actual contents are left untouched (loading a different
      playlist, or a genuinely empty queue, are the existing ways to
      change what's actually queued; "unload" specifically means
      "stop calling this the X playlist," not "clear the queue").
      Verified end-to-end via a temporary debug action exercising the
      full save/load/unload sequence against the real running app -
      confirmed the title reads exactly
      `Melange (TestPL) - "$$$ Royal - Mashup (197)"` after loading and
      correctly reverts to `Melange - "$$$ Royal - Mashup (197)"`
      after unloading - before removing the scaffolding and test data.
- [x] Favorite presets - a star toggle in the corner of the
      visualizer (Gtk.Overlay, same pattern as the nav arrows -
      starred-symbolic/non-starred-symbolic, reflects and toggles
      favorite status for whatever preset is currently showing,
      hover-reveals with the toolbar) plus one on every row in the
      preset browser. Favorites are a purely Python-side concept
      (window.py) unlike the queue - JS never needs to know what's
      favorited, since it doesn't drive any playback decision the way
      the queue does - persisted as JSON at
      `$XDG_CONFIG_HOME/melange/favorites.json` alongside profiles/
      playlists. Also bound to a new `F` keyboard shortcut
      (win.toggle-favorite) and added to the Keyboard Shortcuts
      dialog/README.

      Restructured the preset browser (previously a single searchable
      list) into a tabbed dialog - Presets/Favorites/Queue
      (Adw.ViewStack + Adw.ViewSwitcher in the header, same tabbed
      pattern already used for Preferences) - on request, so Favorites
      has a proper home and Queue isn't a separate dialog anymore.
      Presets and Favorites share the same search/filter/row-rendering
      code (build_preset_search_list), just backed by a different
      Gtk.StringList; each row now has both a favorite-star and the
      existing "add to queue" button. The Queue tab reuses the
      existing queue list/drag-reorder code verbatim - only its
      Loop/Shuffle/Playlists controls moved, from that dialog's own
      header (which doesn't exist anymore) to a small button row above
      the list, since Adw.ViewStack pages share one header (the
      switcher) rather than each page bringing its own.
      `win.show-queue` (and its `Q` shortcut) now opens the browser
      with the Queue tab pre-selected instead of a separate dialog -
      same action name, so the shortcut and the "_Queue…" menu item
      didn't need to change, just what happens when they fire.

      Verified end-to-end via D-Bus: clean startup, opening the
      browser (which builds all three tabs at once) produces no
      errors, win.show-queue correctly switches to the Queue tab,
      the relocated Loop Queue/Shuffle Queue stateful toggles work
      (via SetState, not Activate - a real D-Bus invocation mistake on
      my own part caught and corrected during testing, not a bug in
      the app), toggle-favorite persists correctly to disk, and
      reopening the (now-cached, built-once) dialog afterward still
      works. A separate false alarm was caught and correctly
      diagnosed rather than chased as a bug: an early manual toggle
      test appeared to show removal failing, but was actually the new
      30s default auto-cycle changing the current preset *during* the
      test's own investigation time, so two consecutive toggles were
      silently operating on two different presets - confirmed by
      printing current_preset_name directly and re-testing with calls
      issued back-to-back.
- [x] "Mirror Windows" submenu listing currently open mirrors - on
      request, consolidated all mirror-related menu entries (New
      Mirror Window, Close All Mirrors, and this) into one submenu
      rather than scattering them across the flat menu plus a separate
      dynamic submenu, so it reads as one coherent group. Structured
      as two `<section>`s inside the one `<submenu>` (window.ui) - a
      static one (New Mirror Window/Close All Mirrors) and a dynamic
      one (`open_mirrors_section`, rebuilt at runtime), so rebuilding
      the list of open mirrors never has to touch the static items.
      Clicking a "Mirror N" entry presents that specific window, via
      one parameterized `win.present-mirror` action (an integer
      target - the mirror's number) rather than registering/
      unregistering a separate action per mirror as they open and
      close. `rebuild_mirror_windows_menu` (window.py) runs whenever
      the list changes - both when a mirror opens
      (`new_mirror_window_clicked`) and when one closes
      (`MirrorWindow.on_close_request` - missed on the first pass,
      caught by testing the close path specifically rather than only
      the open path, and fixed before committing). Shows a plain,
      unbound "No mirror windows open" placeholder when the list is
      empty. Verified end-to-end via D-Bus: clean startup (would crash
      immediately on bad menu-item-index retrieval math, same pattern
      already used for Audio Source), opening two mirrors, presenting
      each by number, closing them all, and opening a fresh one
      afterward all produced no errors - including specifically
      re-testing the close path after finding the missed rebuild call
      there.
- [x] Fleshed out keyboard shortcuts - most actions previously only
      reachable via the hamburger menu/header buttons now have
      accelerators too (main.py): Ctrl+O (load preset file), Ctrl+F
      (browse presets), Q (show queue), Ctrl+M (new mirror window),
      Ctrl+Shift+M (close all mirrors), Ctrl+, (preferences) - picked
      to follow well-worn cross-app conventions where one exists
      (Open/Find/Preferences) and to avoid colliding with anything
      already bound otherwise. The Keyboard Shortcuts dialog
      (shortcuts-dialog.ui) picks up each one's actual bound key
      automatically (AdwShortcutsItem's action-name property reads it
      from the accelerator registered for that action, so the two
      can't drift out of sync) - reorganized into Visualizer/Presets/
      Windows/General sections now that there's enough to warrant it,
      and added an explicit-accelerator entry (not action-based, since
      Escape-to-exit-fullscreen isn't a GAction) for Escape, which was
      previously undocumented there despite being real, working
      behavior. README's shortcuts table updated to match. Verified:
      clean template build (would fail loudly on a bad accelerator
      string or malformed .ui), clean startup, opening the Shortcuts
      dialog itself produced no errors, and every action referenced
      from it is confirmed still correctly registered
      (org.gtk.Actions.List). Not independently verified: actually
      pressing each new key combo (no keyboard-input-injection
      capability in this environment).
- [x] Default Cycle Interval to 30s instead of Off - the Preferences
      slider's initial value changed to 30.0 (window.py), and main.js
      now calls `window.setCycleInterval(30)` at startup so the timer
      actually starts, not just so a variable defaults to a number
      nothing schedules. Real bug caught while doing this: the first
      attempt placed that call right after the initial preset loads,
      near the top of the module - but `window.setCycleInterval` isn't
      defined until much further down the file (main.js runs top to
      bottom), so that threw "window.setCycleInterval is not a
      function" every launch. Moved to right before the existing
      `debug("APP_READY")` line, which is deliberately placed after
      everything else in the module has finished defining itself (see
      its own comment) - the same guarantee that already made it the
      right spot for Python to know it's safe to call into the page.
      Verified end-to-end: clean startup, and (via Monitor watching
      the actual log rather than assuming) the preset genuinely
      auto-advanced twice with no manual trigger, both times at
      roughly the 30s mark.
- [x] Fullscreen toggle button in the primary window's header bar
      (window.ui, `fullscreen_button`, bound via `action-name` to the
      existing `win.toggle-fullscreen` action - no new action needed).
      Its icon swaps between view-fullscreen-symbolic and
      view-restore-symbolic via a `notify::fullscreened` handler
      (`update_fullscreen_button_icon`) on the window itself, so it
      stays correct regardless of *how* fullscreen was entered/exited
      (the button, F11, or Escape all end up flipping the same
      property rather than needing individual updates). Removed the
      "Toggle Fullscreen" hamburger menu entry as redundant now that
      it's reachable via a visible header button as well as the
      existing F11 shortcut - three ways to reach the same action was
      one too many, and it was the least necessary of the three, so it
      was the one that got cut. Verified: clean flatpak-builder
      template validation (would fail loudly on a bad widget/property
      reference in window.ui), clean startup, and toggling
      win.toggle-fullscreen (the same action the button triggers)
      in and back out via D-Bus produced no errors, confirming
      notify::fullscreened fires and update_fullscreen_button_icon
      runs cleanly on both transitions. Not independently verified:
      actually clicking the button (no GUI interaction capability in
      this environment).
      Mirror windows (mirror_window.py) got the same button/icon-swap
      treatment on request, reusing each mirror's own existing
      win.toggle-fullscreen action the same way. Verified the same way
      as the primary: creating a mirror and toggling its
      win.toggle-fullscreen via D-Bus produced no errors entering or
      exiting fullscreen.
- [x] Preset-nav arrows moved to GTK - they used to be part of the
      page itself (HTML buttons drawn on the canvas, index.html/
      main.js), which meant a mirror window (showing only the
      webview's own rendered content via Gtk.WidgetPaintable) also
      showed them, as inert non-interactive clutter (Gtk.Picture never
      forwards input back to a paintable's source). Moved to two real
      Gtk.Button widgets (window.py), overlaid on the webview via a
      Gtk.Overlay wrapping it, with the same circular/translucent
      look and hover-reveal-then-fade behavior (now tied to the same
      toolbar auto-hide state as the header bar, via a new
      set_nav_arrows_visible, rather than a per-button CSS :hover
      zone) - so they no longer appear in mirror windows at all, and
      still look/behave the same in the primary window. The existing
      15%-edge-of-window carve-out in the drag-to-move gesture
      (on_window_drag_pressed) is kept, now guarding against dragging
      the window when a click lands on a nav button rather than
      WebKit's own hit-testing swallowing the click. The buttons call
      next_preset()/previous_preset() directly (same lock-check/toast
      path as every other trigger) rather than round-tripping through
      the JS debug-message channel the HTML buttons used to need -
      that channel's "NAV_NEXT" message is still used by the cycle
      timer (main.js scheduleCycleTick), so it wasn't removed
      entirely, only the now-dead "NAV_PREVIOUS" side of it (nothing
      sends that anymore) and the arrows' own listeners.
      Verified: clean startup (would have failed loudly if the
      Overlay/button construction were broken), win.next-preset/
      win.previous-preset (the same methods the buttons call) advance
      and reverse correctly with no errors, and creating a mirror
      window afterward still works with no errors and no second
      WebKitWebProcess spawned - confirming the webview's move into an
      Overlay didn't break WidgetPaintable's tracking of it. Not
      independently verified by hand: actually clicking the buttons or
      seeing the hover-reveal fade, and confirming visually that they
      no longer appear in a mirror window (no GUI interaction or
      screenshot capability in this environment).
- [x] Multiple visualizer windows (mirror mode, for multi-monitor
      setups) - "New Mirror Window…" in the primary window's menu
      opens an additional window (mirror_window.py, `MirrorWindow`)
      showing a true pixel mirror of the primary's webview via
      `Gtk.WidgetPaintable.new(primary.webview)` displayed in a
      `Gtk.Picture` - GTK's own built-in "show this live widget's
      rendered content somewhere else" mechanism, GPU-composited by
      GTK itself. Deliberately NOT a second Butterchurn/WebKit
      instance (an earlier design that synced separate instances via
      broadcast preset/settings messages was scrapped once it was
      clear a true pixel mirror was wanted instead) - a mirror window
      costs one extra GTK window and a Picture widget, no extra
      WebKitWebProcess/JS engine/audio-sync bridge, so it doesn't add
      the several-hundred-MB-per-window cost a second real WebKit
      instance would (see the RAM investigation elsewhere in this
      file). The primary "controls" mirrors in the simplest possible
      sense - they have no independent state or behavior at all, only
      ever showing whatever the primary is currently rendering. Since
      it's the primary's actual live webview being shown, not a copy,
      anything the page renders appears in the mirror too - there's
      only one underlying DOM, and Gtk.Picture doesn't forward input
      back to a paintable's source, so nothing in the page is
      interactive there. This included the on-canvas preset-nav arrows
      at first (inert clutter in the mirror as a result) - see the
      "Preset-nav arrows moved to GTK" entry below, which moved them
      out of the page entirely so this no longer applies to them.

      A real, serious bug was found and fixed while building this:
      returning False from a window's "close-request" handler (the
      usual "let the default handler run" convention) turned out to
      leave the window fully alive rather than closing it - confirmed
      via get_visible() staying True regardless of whether an explicit
      self.destroy() was also called first. This wasn't just a mirror
      issue - the same broken pattern had been added to the *primary*
      window's own close-request handler (for the mirror-cascade
      logic below), meaning closing the main window would have stopped
      working entirely. Fixed by destroying from a deferred idle
      callback and returning True instead, verified on both windows:
      get_visible() correctly flips to False, and - critically -
      closing the primary while a mirror is open now cascades through
      both and the whole process exits cleanly (checked via the actual
      process list, not just widget state). A related crash (toggling
      fullscreen on a mirror, but only *after* it had been through the
      broken close path) turned out to be a downstream symptom of this
      same bug, not a fullscreen-specific issue - confirmed by
      reproducing fullscreen toggling safely many times over on a
      mirror that was never touched by the broken close path.

      Mirrors get their own F11 fullscreen + Escape-to-exit (so each
      can be fullscreened independently once dragged to its target
      monitor - GTK/Wayland doesn't let an app auto-position a window
      onto a specific monitor, so that drag is a manual step, not
      something this automates), the same draggable-from-anywhere and
      toolbar-auto-hide behavior as the primary window (simpler here
      since Gtk.Picture, unlike WebKit, doesn't swallow input events -
      no CAPTURE-phase controllers or synthetic-motion filtering
      needed), a title that includes its mirror number and the current
      preset name (kept in sync via the primary's own PRESET_NAME
      handling - see `current_preset_name`/`update_mirror_titles`), a
      header button to instantly match the primary window's current
      size, and a header button to double as a quick way to
      raise/focus the primary. A "Find Main Window" header button
      (guaranteed reliable - a plain button click has no
      click-vs-drag ambiguity to get wrong) does this unconditionally
      now, added after two attempts at double-click detection on the
      picture/header bar were each reported as not actually working:
      the first (a single GestureClick's "pressed" handler, calling
      begin_move() straight away whenever n_press was 1) had a real,
      identified bug - begin_move() grabs the pointer for an
      interactive move the moment the *first* press of a would-be
      double-click happens, before GTK ever gets a chance to recognize
      a second press following it, so the click sequence gets consumed
      by the move grab instead of delivered as a second discrete
      press. The fix (splitting drag and click-counting across a
      Gtk.GestureDrag, which only starts a move once real motion
      happens, and a separate CAPTURE-phase Gtk.GestureClick for
      double-click counting) was well-reasoned and didn't error, but
      was *also* reported as still not working - unverifiable further
      in this environment, which has no way to simulate real pointer
      gestures to confirm GTK's gesture arbitration behaves as
      expected. Both double-click handlers are left in place (harmless
      if they don't fire), but the button (`bring_to_attention`, see
      below) is now the actually-reliable way to do this.

      `bring_to_attention` (MelangeWindow) does three things together:
      present()s the window, reveals its toolbar even if it had
      already auto-hidden (present() alone would otherwise bring an
      empty-looking header-less window to the front), and briefly
      flashes the header bar to the accent color a few times via a CSS
      keyframe animation (`.melange-header.attention-flash` in
      style.css) - GTK4 has no OS-level window-shake/"demand
      attention" API to call into any more (Wayland deliberately
      restricts that kind of app-initiated attention-grabbing, unlike
      old X11 urgency hints), so a CSS-driven flash on the header
      itself is the standard GNOME-native substitute. Verified end-to-
      end (present + reveal + flash + the timer-based class removal
      after) via a temporary debug action, including calling it
      several times in rapid succession with no errors.
      The picture fills the window completely
      (Gtk.ContentFit.FILL) even if that distorts the aspect ratio,
      rather than the default letterboxed CONTAIN. "Close All Mirrors"
      is available from the primary's menu too. A single click on the
      mirror is skipped (rather than attempting to drag it) when it's
      already maximized - dragging a maximized
      surface is meaningless and was a likely trigger for a real
      corrupted-picture symptom, see the rotated-monitor freeze entry
      under Urgent, which also covers a still-unresolved freeze issue
      specific to this feature.

      Verified: confirmed Gtk.WidgetPaintable correctly tracks a live
      WebKit.WebView (intrinsic size matched the source, both widgets
      realized/mapped, no errors) via a throwaway test run through the
      app's real launch path before building the feature on top of it.
      End-to-end, repeatedly, via org.gtk.Actions over D-Bus (window-
      level actions turned out to be introspectable that way): mirror
      creation spawns no second WebKitWebProcess; fullscreen toggling
      a healthy mirror in and out produces no errors; close-all-
      mirrors and closing the primary with a mirror open both
      correctly tear everything down and the process fully exits.
      D-Bus action-group objects were found to keep responding to
      calls for a while after their owning window is destroyed - a
      red herring in this environment's testing methodology, not a
      real bug (get_visible() is the reliable signal, not whether the
      D-Bus path still answers). Not independently verified by hand:
      actually dragging a mirror to a second monitor and confirming
      the pixels visually match, and the toolbar auto-hide/drag/
      double-click-to-focus interactions (no screenshot or input-
      injection capability in this environment for any of these).
- [x] Shuffle Queue - a Gtk.ToggleButton in the Queue dialog's header
      (win.shuffle-queue, same stateful-action pattern as Loop Queue).
      Turning it on shuffles presetQueue in place (Fisher-Yates), then
      nextPreset() just drains front-to-back as always - a first
      attempt picked a random index on every draw instead, which
      turned out biased (the same item could come up twice in a row,
      or another could sit unplayed for an arbitrarily long stretch),
      caught before committing and replaced with the in-place shuffle.
      Reordering the array means the Queue dialog's visible order
      changes when shuffle turns on (no separate "original order" is
      kept to restore if it's turned back off - a deliberate
      trade-off). Loading a playlist (setQueue) also shuffles on
      arrival if Shuffle Queue is already on. Verified offline
      (Node, 60k trials of a 3-item queue): all 6 permutations came up
      with near-equal frequency, confirming no bias, and a 5-item
      shuffle round-trip kept the same items with none lost or
      duplicated.
- [x] Save/load playlists + Loop Queue - a "Playlists…" button in the
      Queue dialog opens a Profiles-tab-style list (a "Save Current
      Queue as Playlist…" row at the top, then a row per saved
      playlist with Load/Delete), persisted as JSON at
      `$XDG_CONFIG_HOME/melange/playlists.json` next to profiles.json.
      Loading a playlist replaces the queue wholesale via a new JS
      `setQueue()` (unknown/removed preset names are dropped rather
      than rejecting the whole playlist) and goes through the same
      announceQueue()/QUEUE: round trip every other queue mutation
      does, rather than Python writing self.preset_queue directly.
      Also added a Loop Queue toggle (win.loop-queue, a stateful
      action bound straight to a Gtk.ToggleButton in the Queue
      dialog's header via action_name) - off keeps today's behavior
      (the queue drains and empties as it plays), on rotates each
      played item to the back instead of discarding it, so the same
      queue/playlist repeats indefinitely without falling through to
      shuffle/sequential once it's been played through. Verified:
      clean startup both with no saved playlists and with a
      hand-written playlists.json: every widget-construction step
      build_playlists_dialog/build_playlist_row use (including
      Adw.PreferencesGroup.add/remove used standalone, outside a
      PreferencesPage) was also exercised in isolation to confirm no
      errors. Not independently verified by hand: actually clicking
      through Save/Load/Delete/Loop in the running dialogs (no GUI
      automation available in this environment).
- [x] Settings profiles - a fourth "Profiles" tab in the Preferences
      dialog itself (alongside Audio/Playback/Rendering, rather than a
      separate top-level dialog - profiles are snapshots *of* those
      other tabs, so they belong inside Preferences, not next to it)
      lists named, saved snapshots of every Preferences control
      (sensitivity, cycle interval/jitter, blend time, mesh size,
      framerate, render scale, anti-aliasing, beat cycle/mode/
      sensitivity/cooldown/silence floor), with Load/Delete per row
      and a "Save Current Settings as Profile…" row at the top
      (Adw.AlertDialog with a name entry). Persisted as JSON at
      `$XDG_CONFIG_HOME/melange/profiles.json` (the Flatpak-sandboxed
      config dir - no manifest permission changes needed). Loading a
      profile calls each control's own existing setter
      (`Gtk.Scale.set_value`/`Adw.SwitchRow.set_active`/
      `Adw.ComboRow.set_selected`), which re-fires that control's
      already-wired change handler - so applying a profile reuses the
      exact same path a manual slider drag would, rather than needing
      a second way to push values into the visualizer. Verified: clean
      startup with the new dialog/actions wired in, the sandboxed
      config directory gets created on first launch, a hand-written
      profiles.json with two profiles loads back without error, and
      every getter/setter pair `profile_fields()` relies on was
      exercised directly against real widgets outside the full app.
      Not independently verified by hand: actually clicking Load/Save/
      Delete in the running dialog (no GUI automation available in
      this environment - same limitation noted elsewhere in this
      file).
- [x] Trimmed unused WebKit settings/persistence (webview.py) -
      audited every `WebKitSettings enable-*` flag against what the
      page actually uses (confirmed via grep: no localStorage/
      IndexedDB, no `<video>`/MediaSource, no links, no real
      navigation - presets switch entirely via JS, not URL changes -
      and native GTK fullscreen is used instead of the JS Fullscreen
      API). Disabled html5_database, html5_local_storage, page_cache,
      mediasource, media_capabilities, fullscreen (JS API),
      resizable_text_areas, tabs_to_links, smooth_scrolling, and
      site_specific_quirks. Left webaudio/webgl/javascript/media_stream
      alone - all genuinely used (WebGL rendering, Web Audio pipeline,
      getUserMedia for microphone mode). Also switched to an ephemeral
      `WebKit.NetworkSession` instead of the default persistent one -
      this page only ever talks to its own localhost server and has
      nothing worth remembering between runs, so there's no reason to
      pay for on-disk cookie/HTTP-cache/database backing stores.
- [x] Lazy-load the baron preset pack instead of eagerly loading all
      ~760 presets (5+MB combined) at startup. Root cause:
      butterchurn-presets-baron's own generated `dist/index.js` does
      `presets[name] = await import('./presets/<name>.json')` as a
      top-level await for every single preset, unconditionally, the
      moment the module is imported - ES module evaluation blocks
      until all of a module's top-level awaits settle, so just
      importing that module (even only to ask it for preset *names*)
      forced every preset's full JSON payload to be fetched and parsed
      up front. Confirmed via the real request log: previously
      hundreds of individual preset `.js` GETs fired in the first
      couple seconds of every launch, before a single preset had even
      been chosen. Fixed by bypassing that module entirely - main.js
      now uses `import.meta.glob()` (non-eager) directly against the
      raw preset JSON files to get names/loaders without invoking any
      of them, and only resolves+parses a given preset's content
      (`resolvePreset`) the moment it's actually about to be shown,
      caching it after that. Verified after the change: startup does
      exactly one asset fetch (the main JS bundle) instead of
      hundreds, and dozens of distinct baron presets loaded correctly
      with zero errors during real navigation. Core butterchurn-presets
      (the non-baron base pack) is left as-is - it's a single
      pre-bundled ~640KB file with no per-preset splitting possible
      without forking it, small enough not to be worth chasing.
      Steady-state RSS during active browsing wasn't cleanly
      isolated - the window is on the real desktop and something/
      someone was actively navigating through many presets during
      testing, which confounds any before/after RSS comparison once
      navigation starts (each newly-viewed preset, lazy or not, costs
      a real WebGL shader compile) - but the startup-cost elimination
      itself is unambiguous and directly verified.
- [x] Investigated RAM usage (WebKit) - watched RSS of the python/GTK
      process, WebKitNetworkProcess, and WebKitWebProcess over several
      minutes while idle with system audio playing. WebKitWebProcess
      climbed noticeably during the first ~30s (warm-up: JIT tiering,
      shader/texture caches) then oscillated in a bounded range rather
      than growing without limit - not a hard leak. Found and fixed
      two real inefficiencies in the audio hot path that were driving
      unnecessary allocation/GC churn on every chunk (tens of times a
      second, for as long as audio plays):
      1. The AudioWorkletProcessor's PCM sample queue (main.js,
         `setupPCM`) was a plain JS array using `push`/`shift`/
         `splice` - all O(n), called from the real-time audio
         callback (~344 times/sec). Replaced with a fixed-capacity
         ring buffer (typed arrays + read/write indices) for O(1)
         push/pop with no per-sample allocation.
      2. `receiveAudio` (main.js) posted the de-interleaved L/R
         Float32Arrays to the worklet via `port.postMessage()` without
         a transfer list, so the browser structured-clone (copied)
         both arrays on every chunk instead of transferring them
         zero-copy. Now passes `[left.buffer, right.buffer]` as the
         transfer list.
      A third, structural cost was found but not fixed this pass - see
      "Reduce audio-bridge overhead further" above.
- [x] Fixed a double-window bug when launching from GNOME Shell -
      `do_activate()` (main.py) unconditionally created a new
      `MelangeWindow` every time it fired, but GApplication's
      "activate" isn't guaranteed to fire only once (GNOME Shell's
      D-Bus activation path can trigger it more than once for what
      looks like a single launch). Fixed by checking
      `get_active_window()` first and only creating a window if none
      exists yet.
- [x] Scroll-wheel preset navigation - scroll up for next, scroll down
      for previous, throttled (0.35s) so one physical wheel click
      doesn't fire multiple changes
- [x] Shuffle enabled by default (both the JS default and the menu
      toggle's initial state)
- [x] Lower Mesh Size (min 8 -> 2) and Render Resolution Scale
      (min 0.25x -> 0.1x) slider minimums
- [x] Shuffle/random toggle for advancing presets
- [x] Cycle time (auto-advance interval, with an "Off" state)
- [x] Transition/blend time control
- [x] Mesh size setting
- [x] Framerate setting
- [x] About page (credits Butterchurn/jberg, the MilkDrop preset
      converter, and the baron preset pack)
- [x] Preferences dialog (Audio/Playback/Rendering tabs) replacing the
      cramped popover-menu sliders
- [x] Light/Dark/Follow System theme selector (hamburger menu, GNOME
      Text Editor-style circular swatches)
- [x] Header bar tints to the active theme instead of always being dark
- [x] Fullscreen: Esc to exit, toolbar auto-hide (cursor auto-hide still open, see above)
- [x] Baron preset pack merged into the built-in preset list
- [x] Open native Butterchurn (.json) preset files, not just .milk
- [x] Investigate visualizer sensitivity - real bug found: the system-audio capture is genuine interleaved stereo (window.py, channels=2), but receiveAudio (main.js) was decoding it as one flat mono stream, alternating L/R samples together as if they were sequential samples of the same channel. That corrupted the frequency content Butterchurn's bass/mid/treb analysis runs on for every preset, not just stereo-aware ones. Fixed by de-interleaving properly and feeding true stereo through the custom PCM worklet.
- [x] Preset queue - full manager: a "+" button per row in the preset browser adds to a JS-owned queue, a Queue... dialog lists it with up/down/remove per item, and nextPreset() drains the queue before falling back to shuffle/sequential
- [x] Anti-Aliasing toggle, Render Resolution Scale (0.25x-2x canvas pixel buffer, distinct from Mesh Size), and Beat-Driven Cycle (bass-onset detector with a rolling average + cooldown, tapped off the same node feeding Butterchurn so it works for mic or system audio) - all in Preferences
- [x] Cycle Interval Jitter, and tunable Beat Sensitivity/Cooldown/Silence Floor - the beat detector's previously-hardcoded constants exposed as Preferences sliders
- [x] Tempo Tracking beat detection mode - a second, selectable algorithm (Beat Detection Mode dropdown) alongside the original Energy Threshold, aimed at continuously mixed DJ sets where the original struggles (needs loud/quiet contrast a relentless mix doesn't have). Spectral flux onset detection + autocorrelation-based tempo estimation, with an octave-error correction found and fixed during testing, and a second false-positive bug (self-inclusion in the comparison average) found and fixed from real usage logs. Full writeup, references, and measured performance in docs/beat-detection.md.
- [x] Drop detection - runs alongside whichever Beat Detection Mode is selected whenever Beat-Driven Cycle is on. A drop is a rare, sustained, dramatic broadband energy jump, not just another beat, so neither beat mode had any particular affinity for it. Verified against a synthetic groove+buildup+drop track (one correct detection, no false positives during the buildup). Own toast text ("Drop detected...") distinct from a regular beat advance.

- [x] 2026-12-20: removed the "Fun" mini visualizers (DVD Bounce, Boing
  Ball, Utah Teapot) at the user's request - "they just don't react to
  the music very well". Their beat reactions (BassOnsetDetector) went
  with them; git history has all three if a beat-driven kind comes back.
- [x] 2026-12-20: eleven new mini visualizers to replace the Fun group, all
  drawing the sound directly (no beat detection, which is what made the
  Fun ones feel unrelated to the music): Radial Spectrum, Chromagram,
  Loudness History, Speaker, Stereo Field, Frequency Rings, Lissajous
  Trails, Tunnel, Dynamics Meter, Tuner, Particle Fountain. Same core
  settings as the rest (Colors with Match, Background, Window).
- [x] 2026-12-20: six more: Starfield, Audio Terrain, Polar Waveform,
  Spectral Bloom, Piano Roll, Retro Meters (25 kinds now).
