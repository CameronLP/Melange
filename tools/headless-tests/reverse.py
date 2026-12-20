# Reverse Colors changes the colors actually drawn - rev2.py only checks
# the reversed palette table, and a second flip in mode_color cancelled
# it out on screen (Cairo pixels and the GL color tables alike).
import gi, os, math, sys, traceback, cairo
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
if not os.environ.get("MELANGE_MINI_RENDERER"):
    os.environ["MELANGE_MINI_RENDERER"] = "cairo"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange import window as W
W.MelangeWindow.start_system_audio = lambda self, *a, **k: setattr(self, "current_sink", "")
from melange.main import MelangeApplication
from melange import aux_window as A
from melange import mini_visualizer_base as B
errors = []; sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
def lit_colors(aw, reverse):
    aw.reverse_colors = reverse
    if aw.kind == "peak":
        aw.peak_left = aw.peak_right = 0.95; aw.peak_hold_left = aw.peak_hold_right = 0.0
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 200)
    aw.on_draw(aw.drawing_area, cairo.Context(surf), 200, 200); surf.flush()
    d = bytes(surf.get_data()); lit = {}
    for y in range(0, 200, 4):
        for x in range(0, 200, 4):
            b, g, r = d[(y * 200 + x) * 4:(y * 200 + x) * 4 + 3]
            if max(r, g, b) > 60: lit[(x, y)] = (r, g, b)
    return lit
def run(win):
    sig = [math.sin(i * 0.05) * 0.8 for i in range(2048)]
    for kind in ("peak", "vu", "spectrum", "oscilloscope"):
        aw = A.AuxVisualizerWindow(win, kind); aw.color_style = "gradient"; aw.line_gradient = "rainbow"
        for _ in range(3): aw.push_audio(sig, sig)
        a, b = lit_colors(aw, False), lit_colors(aw, True)
        both = [k for k in a if k in b]
        changed = sum(1 for k in both if max(abs(p - q) for p, q in zip(a[k], b[k])) > 40)
        check(f"{kind}: Reverse Colors recolors what's drawn", both and changed > len(both) * 0.5, f"{changed}/{len(both)} px")
        # What the GL renderers build their color table from, during a frame.
        aw.reverse_colors = True
        with aw.effective_colors():
            first, last = aw.mode_color(0.0), aw.mode_color(1.0)
        want_first, want_last = B.palette_color("rainbow", 1.0), B.palette_color("rainbow", 0.0)
        close = lambda u, v: max(abs(p - q) for p, q in zip(u, v)) < 1e-6
        check(f"{kind}: reversed color table runs high -> low (GL)", close(first, want_first) and close(last, want_last))
        aw.close()
    print("errors", len(errors), errors[:1], flush=True)
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
