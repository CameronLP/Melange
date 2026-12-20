# FPS counter: Preferences > Visualizer > Show FPS Counter shows, in the
# main window and every mini visualizer (GL and Cairo), the frames each
# actually drew per second; off hides them all; the switch is saved.
import gi, os, sys, math, array, json, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange import window as W
W.MelangeWindow.start_system_audio = lambda self, *a, **k: setattr(self, "current_sink", "")
from melange.main import MelangeApplication
errors = []; sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
CH = 1878
chunks = []
for c in range(32):
    a = array.array("h")
    for n in range(CH):
        v = int(9000 * math.sin((c * CH + n) * 0.03)); a.extend((v, v))
    chunks.append(a.tobytes())
def fps_of(label):
    text = label.get_label()
    try: return float(text.split()[0])
    except ValueError: return None
def run(win):
    k = [0]
    GLib.timeout_add(43, lambda: (win.forward_audio_to_aux_windows(chunks[k[0] % 32]), k.__setitem__(0, k[0] + 1), True)[2])
    check("off by default", not win.show_fps and not win.fps_label.get_visible())
    win.lookup_action(W.AUX_WINDOW_ACTIONS["spectrum"]).change_state(GLib.Variant("b", True))
    check("mini visualizer: hidden while off", not win.aux_windows["spectrum"].fps_label.get_visible())
    win.show_fps_row.set_active(True)
    # Opened after turning it on: must show it too.
    win.lookup_action(W.AUX_WINDOW_ACTIONS["vu"]).change_state(GLib.Variant("b", True))
    marks = {}
    def start():
        marks["t"] = GLib.get_monotonic_time()
        marks["main"] = win.projectm_view.frames_drawn if win.projectm_view else 0
        marks.update({kd: aw.frames_drawn for kd, aw in win.aux_windows.items()})
        GLib.timeout_add(4000, measure); return False
    def measure():
        dt = (GLib.get_monotonic_time() - marks["t"]) / 1e6
        true = {"main": ((win.projectm_view.frames_drawn if win.projectm_view else 0) - marks["main"]) / dt}
        true.update({kd: (aw.frames_drawn - marks[kd]) / dt for kd, aw in win.aux_windows.items()})
        shown = {"main": fps_of(win.fps_label)}
        shown.update({kd: fps_of(aw.fps_label) for kd, aw in win.aux_windows.items()})
        gl = {kd: aw.gl_canvas is not None for kd, aw in win.aux_windows.items()}
        print("true fps", {k: round(v, 1) for k, v in true.items()}, "shown", shown, "GL", gl, flush=True)
        check("main window: visible", win.fps_label.get_visible())
        for key in ("main", "spectrum", "vu"):
            label = win.fps_label if key == "main" else win.aux_windows[key].fps_label
            ok = shown[key] is not None and abs(shown[key] - true[key]) <= max(3, true[key] * 0.25) and true[key] > 1
            check(f"{key}: shows the frames it really draws", label.get_visible() and ok, f"shown {shown[key]}, true {true[key]:.1f}")
        header_test(); return False
    # With the header bar showing, the readout must sit below it (the
    # content runs under the header); hidden, back in the corner.
    def header_test():
        aw = win.aux_windows["spectrum"]
        pairs = [("main", win, win.toolbar_view, win.headerbar, win.fps_label),
                 ("spectrum", aw, aw.toolbar_view, aw.header, aw.fps_label)]
        for _, w, view, header, label in pairs: view.set_reveal_top_bars(True)
        def shown():
            for name, w, view, header, label in pairs:
                ok_h, hb = header.compute_bounds(w); ok_l, lb = label.compute_bounds(w)
                check(f"{name}: below the header bar while it shows", ok_h and ok_l and lb.get_y() >= hb.get_y() + hb.get_height() - 1,
                      f"label top {lb.get_y():.0f}, header bottom {hb.get_y() + hb.get_height():.0f}")
                view.set_reveal_top_bars(False)
            GLib.timeout_add(800, hidden); return False
        def hidden():
            for name, w, view, header, label in pairs:
                ok_l, lb = label.compute_bounds(w)
                check(f"{name}: back in the corner when the header hides", ok_l and lb.get_y() <= 20, f"label top {lb.get_y():.0f}")
            finish(); return False
        GLib.timeout_add(800, shown)
    def finish():
        win.show_fps_row.set_active(False)
        check("off hides every counter and stops the timer",
              not win.fps_label.get_visible() and not any(aw.fps_label.get_visible() for aw in win.aux_windows.values()) and win.fps_timer is None)
        win.show_fps_row.set_active(True)
        win.save_settings()
        d = json.load(open(f"{OUT}/config/melange/settings.json"))
        check("the switch is saved", d.get("preferences", {}).get("visualizer/Show FPS Counter") is True, str({k: v for k, v in d.get("preferences", {}).items() if "FPS" in k}))
        print("errors", len(errors), errors[:1], flush=True)
        print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
    GLib.timeout_add(2500, start)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
