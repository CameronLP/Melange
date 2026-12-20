# Headless GUI tests

Scripts written while building the mini visualizers, Now Playing and
other features. Each one drives the installed Flatpak build inside a
headless GNOME compositor, so it never touches your desktop, and with an
isolated config, so it never touches your settings. They print
`PASS`/`FAIL` lines and a `SUMMARY`.

They aren't a polished suite yet: step 2 of the mini visualizer refactor
(see TODO.md) is meant to turn the useful ones into one.

## Running one

```sh
flatpak-builder --user --install --force-clean build-dir com.cameronlp.Melange.json

OUT=$(mktemp -d); mkdir -p "$OUT/config"
mutter --headless --no-x11 --virtual-monitor 1920x1080 --wayland-display melange-headless &
env -u DISPLAY WAYLAND_DISPLAY=melange-headless \
    flatpak run --env=OUT_DIR="$OUT" --env=GDK_BACKEND=wayland \
    --env=PYTHONPATH=/app/share/melange --env=PYTHONUNBUFFERED=1 \
    --filesystem="$OUT" --command=python3 com.cameronlp.Melange - \
    < tools/headless-tests/auxfuzz.py
```

Then stop that mutter, and any Melange instances the test started
(`flatpak ps`, `flatpak kill <instance>`). Don't kill your own Melange.

A few scripts run in phases, to check that something survives a
restart. Run them once per phase, in order, with the same `OUT` and an
extra `--env=PHASE=...`:

| Script | Phases, in order |
| --- | --- |
| `remember.py` | `1`, `2` |
| `periodic.py` | `fresh`, `reopen`; then `old` with a fresh `OUT` |

Some scripts expect audio. For silent audio, make a null sink and feed it
noise, then point Melange's audio source at it:

```sh
pactl load-module module-null-sink sink_name=melange_leaktest
gst-launch-1.0 audiotestsrc wave=pink-noise ! audioconvert ! pulsesink device=melange_leaktest &
```

## What they cover

| Script | Checks |
| --- | --- |
| `screenshots.py` | Takes the screenshots in `docs/screenshots/` (not PASS/FAIL): copy the PNGs it's named for from `$OUT_DIR`. Uses made-up audio, track and device names, so it needs no null sink |
| `glspike.py` | GPU mini visualizers (phase 1): Cairo vs GL screenshots, picture difference and CPU per Spectrum/Spectrogram setup (not PASS/FAIL) |
| `silence.py` | Silence gate: mini visualizers hold their last frame after 3 s of digital silence, resume on sound; Keep Drawing During Silence keeps them going and is saved |
| `autohide.py` | Header bar auto-hide (main window in fullscreen, then a maximized mirror): once hidden, small synthetic motion events keep it hidden; real movement brings it back |
| `reverse.py` | Reverse Colors changes the colors actually drawn (Peak, VU, Spectrum, Oscilloscope pixels) and the color table GL builds during a frame |
| `narrow.py` | Narrow windows: at every width from 100 to 300 px, the visualizer is laid out no wider than the window (the header bar fits) |
| `fps.py` | FPS counter: off by default; Show FPS Counter shows the frames really drawn per second in the main window and in GL and Cairo mini visualizers (including ones opened later); off hides them all; saved |
| `audiodelay.py` | Output delay: reads a sink's latency from pw-dump output; holds captured audio back by it (plus Extra Delay) before any visualizer gets it, in order and on time; straight through when off; source changes drop held audio; the Preferences rows exist and are saved |
| `perf.py` | Per-kind mini visualizer CPU cost (not PASS/FAIL) |
| `mem.py` | RSS and Python heap at startup and with 6 mini visualizers (not PASS/FAIL) |
| `efficiency.py` | Framerate default, color sampling only when used, pause snapshot freed, pactl off the main thread and killed with Melange, lazy preset tree |
| `drawfuzz.py` | Every kind's drawing at extreme settings and sizes |
| `leaks.py` | RSS growth and survivors across open/close/render rounds |
| `auxfuzz.py` | Every control in every mini visualizer kind's settings dialog, at extreme values and sizes |
| `persist.py` | Mini visualizer settings and size are saved and restored |
| `colors.py` | The Colors group: which rows each Color Style / Gradient / Palette shows, old-setting conversions |
| `bg.py` | Background: all six choices, what each paints, old-mode conversions |
| `rev2.py` | Reverse works for every kind and gradient |
| `pan.py` | 3D pan and Center View; Main Visualizer Off page layout |
| `settings_dialog.py` | Settings dialog: button/Escape/menu open and close, attached vs floating by window size, switching on resize |
| `mirror_hidden.py` | Mirrors keep playing while the main window is covered or minimized: live frames, right way up, buffers recycled, switch back |
| `close_timers.py` | Toolbar auto-hide timers are cancelled when a mirror or mini visualizer closes, so none fires on the disposed window |
| `dialog_close_race.py` | Known libadwaita crash repro (not PASS/FAIL; see TODO.md) |
| `osc.py`, `peak.py`, `vstest.py`, `square.py`, `fit.py` | Oscilloscope, Peak, Vector Scope, square scopes, 3D framing |
| `outline.py`, `npbg.py`, `ph2.py` | Now Playing outline, background, placeholder icon |
| `rc.py`, `off.py`, `turnon.py`, `qw.py`, `sidebar.py` | Main window: right-click menu, Main Visualizer off/Turn On, quick wins, sidebar shortcuts |
| `newkinds.py` | The seventeen newer kinds (Radial Spectrum to Retro Meters): the music changes each picture; every style, Color Style, Match and size draws; settings open. Known inputs give known readings: 440, 261.6, 110 and 82.4 Hz tones read A4, C4, A2 and E2 within 5 cents, a rich G3 isn't read as an overtone; a C major chord lights C, E and G; hard-left, centred and hard-right tones sit left, centre and right; a -6 dBFS sine reads -9 dB loudness and 3 dB dynamics; bass moves the inner ring, the low radial bars and the speaker cone (treble only the tweeter); louder bass throws the fountain higher and treble throws sparks; the animated kinds settle and stop drawing when the audio stops, draw at the Frame Rate and stop their timer on close; Reset All clears history. Piano Roll writes a C4 E4 G4 C5 melody in order and shows a C major chord; Retro Meters' bass needle follows bass only, treble treble only, and they fall back to rest; Starfield flies faster when louder; Audio Terrain and Spectral Bloom raise the band that's playing; Polar Waveform swells with loudness; each animated one stops drawing in silence. |
| `hosting.py` | Show in One Window: open minis share the grid window (their own windows hidden), each cell draws the music, the right-click menu acts on the mini (`mini.*`), Settings opens over the grid, Close removes it and turns its switch off, a closed hosted window is freed, switching off puts each back in its own window (still drawing), switching on moves open windows in, closing the grid closes what's in it. Main Window Shows: the chosen mini fills the main window, projectM is paused and hidden, the preset arrows hide, it draws, a mini of the same kind is separate, switching kinds replaces it, Close goes back to projectM. Layouts: saving records what's open, sizes, together and main view; applying puts it back exactly; saved in settings.json; deleting removes it. |

Known test-only failures: `persist.py` reports 3 `view_hint_shown`
mismatches (the one-time 3D hint correctly re-shows), and `qw.py` has
one check with a stale expectation.
