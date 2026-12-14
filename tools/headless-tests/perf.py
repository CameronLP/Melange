# Per-kind CPU profile of the mini visualizers' draw + audio paths.
#
# Same harness style as the other headless scripts (see README.md): runs
# inside the installed Flatpak under headless mutter, isolated config.
# Not PASS/FAIL - it prints measurements:
#
#   push      ms per push_audio() call (1024 stereo frames, gain 1.0)
#   cheap     ms per draw frame with no new spectrogram/terrain row
#   expens    ms per draw frame that appends a new column/row (the
#             steady-state cost for spectrogram/terrain/waterfall, and
#             any 3D kind while the camera rotates)
#   tick      ms per dvd_tick()/pipes_tick() + draw (their own timers)
#
# Plus a cProfile top-15 for the heaviest kinds, and a shared-FFT
# reference number (what window.py pays once per chunk).

import gi, os, math, time, random, cProfile, pstats, io
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk
import cairo

OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange import aux_window as A
from melange.aux_window import FFT_SIZE, spectrum_magnitudes
from melange.mini_visualizer_base import update_main_visualizer_palette

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)

DEFAULT_SIZES = {
    "vu": (360, 220), "xy": (400, 400), "oscilloscope": (360, 220),
    "vectorscope": (400, 400), "spectrum": (360, 220), "spectrogram": (360, 220),
    "terrain": (520, 360), "waterfall": (520, 360), "peak": (360, 220),
    "dvd": (480, 320), "pipes": (520, 360),
}
SPECTRAL = ("spectrum", "spectrogram", "terrain", "waterfall", "pipes")
KINDS = ["vu", "peak", "oscilloscope", "xy", "vectorscope", "spectrum",
         "spectrogram", "terrain", "waterfall", "dvd", "pipes"]

CHUNK = 1024  # stereo frames per push_audio call

def make_signal(n):
    rng = random.Random(1234)
    vals, noise = [], 0.0
    for i in range(n):
        noise = 0.97 * noise + (rng.random() * 2 - 1) * 0.05
        beat = 0.5 + 0.5 * math.sin(2 * math.pi * i / 4410)
        v = (0.25 * math.sin(2 * math.pi * 220 * i / 44100)
             + 0.18 * math.sin(2 * math.pi * 587 * i / 44100)
             + 0.12 * math.sin(2 * math.pi * 1568 * i / 44100)
             + 0.6 * noise)
        vals.append(max(-0.95, min(0.95, v * (0.3 + 0.65 * beat))))
    return vals

SIG = make_signal(120000)
_pos = [0]

# "Small copies of the main visualizer's frame" as sample_colors
# produces: RGBA bytes at a reduced size, twice a second in the real
# app while any aux window (or Now Playing matching) is open. Four
# slowly-drifting variants cycled by the Match bench - the real
# visualizer's palette keeps moving, and the no-op gate in
# update_main_visualizer_palette must not collapse the bench into
# steady-state.
# 32x32: the size sample_colors really reads back (projectm_view.py).
PX_W, PX_H = 32, 32
PIXELS = [
    b"".join(
        bytes((int(255 * (0.3 + 0.6 * abs(math.sin(i * 0.13 + j + k * 0.4)))),
               int(255 * (0.2 + 0.5 * abs(math.sin(i * 0.07 + j * 1.3 + k * 0.3)))),
               int(255 * (0.1 + 0.7 * abs(math.sin(i * 0.31 - j * 0.9 - k * 0.5)))),
               255))
        for j in range(PX_H) for i in range(PX_W)
    )
    for k in range(4)
]

def audio_chunk():
    p = _pos[0] % len(SIG)
    l = SIG[p:p + CHUNK] if p + CHUNK <= len(SIG) else (SIG[p:] + SIG[:CHUNK])[:CHUNK]
    r = [x * 0.92 for x in l]
    mono = [(a + b) / 2.0 for a, b in zip(l, r)]
    _pos[0] += CHUNK
    return l, r, mono

def feed(aw, n):
    for _ in range(n):
        l, r, mono = audio_chunk()
        aw.push_audio(l, r, None, mono)

def force_new_row(aw):
    aw.last_spectrogram_frame_time = 0.0
    aw.last_terrain_frame_time = 0.0
    aw.last_waterfall_frame_time = 0.0
    aw.last_pipes_band_frame_time = 0.0

def bench_draw(aw, w, h, frames, prep=None, warm=12):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    for _ in range(warm):
        if prep: prep(aw)
        aw.on_draw(aw.drawing_area, cr, w, h)
    surf.flush()
    t0 = time.perf_counter()
    for _ in range(frames):
        if prep: prep(aw)
        aw.on_draw(aw.drawing_area, cr, w, h)
    dt = (time.perf_counter() - t0) / frames
    return dt * 1000

def bench_push(aw, calls=200):
    feed(aw, 2)  # make sure buffers are full-size before timing
    chunks = [audio_chunk() for _ in range(calls)]  # as window.py: mix outside
    t0 = time.perf_counter()
    for l, r, mono in chunks:
        aw.push_audio(l, r, None, mono)
    return (time.perf_counter() - t0) / calls * 1000

def bench_tick(aw, w, h, calls):
    # tick + draw, as the per-timer-frame cost the app actually pays
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    tick = aw.dvd_tick if aw.kind == "dvd" else aw.pipes_tick
    for _ in range(10):
        tick(); aw.on_draw(aw.drawing_area, cr, w, h)
    t0 = time.perf_counter()
    for _ in range(calls):
        tick(); aw.on_draw(aw.drawing_area, cr, w, h)
    return (time.perf_counter() - t0) / calls * 1000

def bench_match(aw, w, h, groups=12, per_group=15, prep=None):
    """Steady state with Match on (color_sync=1, "main" palettes) and
    the main visualizer's palette updating twice a second, as the real
    app does while any aux window is open. Returns (ms for the first
    frame after a palette update, ms for the frames between)."""
    aw.color_sync = 1.0
    for attr in ("spectrogram_palette", "terrain_palette", "waterfall_palette"):
        if hasattr(aw, attr):
            setattr(aw, attr, "main")
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    phase = 0
    update_main_visualizer_palette(PIXELS[phase])
    for _ in range(per_group):  # warm up caches
        if prep: prep(aw)
        aw.on_draw(aw.drawing_area, cr, w, h)
    first = steady = 0.0
    for _ in range(groups):
        phase = (phase + 1) % len(PIXELS)
        update_main_visualizer_palette(PIXELS[phase])  # 2 Hz in the real app
        t0 = time.perf_counter()
        if prep: prep(aw)
        aw.on_draw(aw.drawing_area, cr, w, h)
        first += time.perf_counter() - t0
        t0 = time.perf_counter()
        for _ in range(per_group - 1):
            if prep: prep(aw)
            aw.on_draw(aw.drawing_area, cr, w, h)
        steady += time.perf_counter() - t0
    n = groups * (per_group - 1)
    return first / groups * 1000, steady / n * 1000

def profile_draw(aw, w, h, frames, prep=None):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    prof = cProfile.Profile()
    prof.enable()
    for _ in range(frames):
        if prep: prep(aw)
        aw.on_draw(aw.drawing_area, cr, w, h)
    prof.disable()
    buf = io.StringIO()
    pstats.Stats(prof, stream=buf).sort_stats("tottime").print_stats(14)
    return buf.getvalue()

VARIANTS = {
    "oscilloscope": [
        ("rainbow+2048pt", lambda w: (setattr(w, "color_style", "gradient"),
                                      setattr(w, "line_gradient", "rainbow"),
                                      setattr(w, "scope_time_base", 2048))),
    ],
    "xy": [("rainbow", lambda w: (setattr(w, "color_style", "gradient"),
                                   setattr(w, "line_gradient", "rainbow")))],
    "vectorscope": [("rainbow", lambda w: (setattr(w, "color_style", "gradient"),
                                           setattr(w, "line_gradient", "rainbow")))],
    "spectrum": [
        ("led", lambda w: setattr(w, "spectrum_style", "led")),
        ("rainbow", lambda w: (setattr(w, "color_style", "gradient"),
                               setattr(w, "line_gradient", "rainbow"),
                               setattr(w, "spectrum_gradient", "lengthwise"))),
        ("64 bars", lambda w: setattr(w, "num_bars", 64)),
    ],
    "vu": [("led", lambda w: setattr(w, "vu_style", "led")),
           ("needle", lambda w: setattr(w, "vu_style", "needle"))],
    "terrain": [("auto-rotate", lambda w: setattr(w, "terrain_auto_rotate", True))],
    "waterfall": [
        ("auto-rotate", lambda w: setattr(w, "waterfall_auto_rotate", True)),
        ("untextured", lambda w: setattr(w, "waterfall_textured", False)),
        ("flat", lambda w: setattr(w, "waterfall_height_scale", 0.0)),
        ("tall", lambda w: setattr(w, "waterfall_height_scale", 2.0)),
    ],
    "pipes": [("12 pipes", lambda w: setattr(w, "pipes_max_pipes", 12))],
    "peak": [("outline", lambda w: setattr(w, "led_peak_style", "outline"))],
}

rows = []

def run():
    win = app.get_active_window()
    if win is None:
        return True

    print(f"MODULE {A.__file__}", flush=True)
    spectrum_magnitudes(SIG[:FFT_SIZE])  # warm-up (one-time table / library setup)
    t0 = time.perf_counter()
    for _ in range(50):
        spectrum_magnitudes(SIG[:FFT_SIZE])
    shared_ms = (time.perf_counter() - t0) / 50 * 1000
    print(f"REF shared_fft_2048={shared_ms:.3f}ms per call (window.py pays this once per chunk)")

    for kind in KINDS:
        w, h = DEFAULT_SIZES[kind]
        aw = A.AuxVisualizerWindow(win, kind)
        if kind in ("dvd", "pipes"):
            aw.present()
        feed(aw, 6)
        r = {"kind": kind}
        r["push"] = bench_push(aw)
        r["cheap"] = bench_draw(aw, w, h, 150)
        r["expens"] = bench_draw(aw, w, h, 60, force_new_row) if kind in SPECTRAL else None
        r["cheap2x"] = bench_draw(aw, w * 2, h * 2, 100)
        r["expens2x"] = bench_draw(aw, w * 2, h * 2, 50, force_new_row) if kind in SPECTRAL else None
        rows.append(r)

        line = (f"PERF kind={kind:<12} push={r['push']:.3f}ms cheap={r['cheap']:.2f}ms"
                f" expens={r['expens'] if r['expens'] is None else round(r['expens'], 2)}ms"
                f" cheap2x={r['cheap2x']:.2f}ms")
        print(line, flush=True)

        for name, setup in VARIANTS.get(kind, []):
            setup(aw)
            t = bench_draw(aw, w, h, 100, force_new_row if kind in SPECTRAL else None)
            print(f"PERF kind={kind:<12} variant={name:<14} draw={t:.2f}ms", flush=True)
            aw.close(); del aw
            aw = A.AuxVisualizerWindow(win, kind)
            feed(aw, 6)

        if kind in ("dvd", "pipes"):
            # window needs a real allocation for the tick to run
            for _ in range(40):
                GLib.main_context_default().iteration(False)
            if aw.drawing_area.get_width() > 0:
                t = bench_tick(aw, w, h, 100)
                print(f"PERF kind={kind:<12} tick+draw={t:.2f}ms", flush=True)
            else:
                print(f"PERF kind={kind:<12} tick SKIPPED (no allocation)", flush=True)
        aw.close(); del aw

    # Match (color_sync=1) steady state: main palette updating 2x/s
    t0 = time.perf_counter()
    for i in range(20):
        update_main_visualizer_palette(PIXELS[i % len(PIXELS)])
    print(f"REF main_palette_update={(time.perf_counter() - t0) / 20 * 1000:.2f}ms per call"
          " (window.py pays this twice a second while aux windows are open)", flush=True)
    for kind in KINDS:
        w, h = DEFAULT_SIZES[kind]
        aw = A.AuxVisualizerWindow(win, kind)
        feed(aw, 6)
        first, steady = bench_match(aw, w, h, prep=None)
        print(f"PERF kind={kind:<12} match-idle   palette-bump-frame={first:.2f}ms"
              f" steady-frame={steady:.2f}ms", flush=True)
        if kind in SPECTRAL:
            first, steady = bench_match(aw, w, h, prep=force_new_row)
            print(f"PERF kind={kind:<12} match-active palette-bump-frame={first:.2f}ms"
                  f" steady-frame={steady:.2f}ms", flush=True)
            # 0.05s Color Sampling Rate at 30fps: a palette update
            # roughly every other frame (per_group=2).
            first, steady = bench_match(aw, w, h, groups=10, per_group=2,
                                        prep=force_new_row)
            print(f"PERF kind={kind:<12} match-fastpoll(0.05s) bump-frame={first:.2f}ms"
                  f" steady-frame={steady:.2f}ms", flush=True)
        aw.close(); del aw

    heaviest = sorted(rows, key=lambda r: r["expens"] or r["cheap"], reverse=True)[:3]
    for r in heaviest:
        kind = r["kind"]; w, h = DEFAULT_SIZES[kind]
        aw = A.AuxVisualizerWindow(win, kind)
        feed(aw, 6)
        print(f"PROFILE {kind} top functions (60 forced frames at {w}x{h}):", flush=True)
        print(profile_draw(aw, w, h, 60, force_new_row if kind in SPECTRAL else None), flush=True)
        aw.close()

    print("SUMMARY done", flush=True)
    os._exit(0)

app.connect_after("activate", lambda a: GLib.timeout_add(500, run))
app.run([])
