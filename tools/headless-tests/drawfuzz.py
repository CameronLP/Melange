# Draw-path fuzz for the perf-branch changes: every mini visualizer
# kind, extreme attribute values (the same attrs the settings UI
# writes), rendered straight to a Cairo ImageSurface. Catches
# exceptions and reports PASS/FAIL per case - independent of the
# settings-dialog UI, unlike the stale auxfuzz.py (sidebar-era).
import gi, os, sys, traceback, itertools, math, random
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Gdk
import cairo
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange import aux_window as A
from melange.mini_visualizer_base import update_main_visualizer_palette

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)

fails = []
def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label, flush=True)
    if not ok: fails.append(label)

def signal(sig):
    return [math.sin(i * 0.05) * (1.0 if i % 500 < 250 else -0.7)
            for i in range(2048)]

def render(aw, w, h):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    aw.last_spectrogram_frame_time = 0.0
    aw.last_terrain_frame_time = 0.0
    aw.last_waterfall_frame_time = 0.0
    aw.last_pipes_band_frame_time = 0.0
    aw.on_draw(aw.drawing_area, cr, w, h)
    surf.flush()

def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known:
        return True
    l = signal(None); r = [x * -0.9 for x in l]
    mono = [(a + b) / 2.0 for a, b in zip(l, r)]
    total = 0

    for kind in A.AUX_WINDOW_TITLES:
        for ci, overrides in enumerate(SETTINGS_CASES.get(kind, [{}])):
            aw = A.AuxVisualizerWindow(win, kind)
            for name, value in overrides.items():
                try: setattr(aw, name, value)
                except Exception:
                    pass
            try:
                for _ in range(4):
                    aw.push_audio(l, r, None, mono)
                render(aw, 360, 220)
                render(aw, 900, 600)
                render(aw, 2, 2)
                render(aw, 120, 80)
                check(f"{kind} case {ci} ({overrides.get('case', 'default')})", True)
            except Exception:
                print(traceback.format_exc(), flush=True)
                check(f"{kind} case {ci} ({overrides.get('case', 'default')})", False)
            aw.close(); del aw
            total += 1

    # matched + reverse + main palettes across every kind at once:
    # apply_effective_colors / colors_stale path
    wins = []
    try:
        for kind in A.AUX_WINDOW_TITLES:
            aw = A.AuxVisualizerWindow(win, kind)
            aw.color_sync = 1.0
            aw.reverse_colors = True
            for attr in ("spectrogram_palette", "terrain_palette",
                         "waterfall_palette"):
                if hasattr(aw, attr): setattr(aw, attr, "main")
            aw.push_audio(l, r, None, mono)
            wins.append(aw)
        update_main_visualizer_palette(bytes([120, 40, 200, 255] * 1024))
        for aw in wins:
            render(aw, 360, 220); render(aw, 2, 2)
        check("all 11 kinds matched+reversed+main", True)
    except Exception:
        print(traceback.format_exc(), flush=True)
        check("all 11 kinds matched+reversed+main", False)
    for aw in wins: aw.close()

    print(f"SUMMARY {len(fails)} failures of {total + 1} cases", flush=True)
    os._exit(1 if fails else 0)

RAINBOW = {"color_style": "gradient", "line_gradient": "rainbow", "case": "rainbow"}

SETTINGS_CASES = {
    "oscilloscope": [
        {},
        RAINBOW,
        dict(RAINBOW, scope_time_base=2048),
        dict(RAINBOW, scope_time_base=2048, scope_gradient_direction="vertical"),
        dict(RAINBOW, scope_time_base=2048, scope_curved=True),
        dict(RAINBOW, scope_time_base=2048, scope_curved=True,
             scope_gradient_direction="vertical"),
        dict(color_style="gradient", line_gradient="fire", scope_time_base=2048),
    ],
    "xy": [
        {},
        RAINBOW,
        dict(RAINBOW, xy_points=8),
        dict(RAINBOW, scope_curved=True),
        dict(RAINBOW, xy_points=8, scope_curved=True),
    ],
    "vectorscope": [
        {},
        RAINBOW,
        dict(RAINBOW, vector_dot_size=10),
        dict(RAINBOW, xy_points=16),
    ],
    "spectrum": [
        {},
        RAINBOW,
        dict(spectrum_style="led"),
        dict(spectrum_style="led", case="led rainbow", **{
            "color_style": "gradient", "line_gradient": "rainbow"}),
        dict(spectrum_style="led", spectrum_gradient_direction="lengthwise",
             color_style="gradient", line_gradient="rainbow", num_bars=64,
             case="led rainbow lengthwise 64bars"),
        dict(spectrum_style="led", num_bars=64, case="led 64bars"),
        dict(spectrum_style="smooth", num_bars=64, case="smooth 64bars"),
        dict(num_bars=64, spectrum_height_scale=4.0, case="64bars tall"),
    ],
    "spectrogram": [
        {},
        dict(spectrogram_palette="main", case="main"),
        dict(spectrogram_palette="gradient", case="gradient lo/hi"),
        dict(spectrogram_speed=4.0, case="speed 4"),
        dict(spectrogram_vertical=True, case="vertical"),
    ],
    "terrain": [
        {},
        dict(terrain_palette="main", case="main"),
        dict(terrain_palette="gradient", terrain_color_ceiling=0.05, case="gradient ceiling .05"),
        dict(terrain_auto_rotate=True, case="auto-rotate"),
    ],
    "waterfall": [
        {},
        dict(waterfall_palette="main", case="main"),
        dict(waterfall_palette="gradient", waterfall_color_ceiling=0.05, case="gradient ceiling .05"),
        dict(waterfall_auto_rotate=True, case="auto-rotate"),
        dict(waterfall_height_scale=2.0, waterfall_textured=False, case="height textured-off"),
    ],
    "vu": [
        {},
        dict(vu_style="led"),
        dict(vu_style="needle"),
        dict(vu_style="led", color_style="gradient", line_gradient="rainbow", case="led rainbow"),
    ],
    "peak": [
        {},
        dict(peak_scale="linear", case="linear"),
        dict(color_style="gradient", line_gradient="rainbow", case="rainbow"),
    ],
    "dvd": [
        {},
        dict(dvd_beats_enabled=True, case="beats"),
    ],
    "pipes": [
        {},
        dict(pipes_max_pipes=16, case="16 pipes"),
        dict(pipes_beats_enabled=True, case="beats"),
    ],
}

app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
