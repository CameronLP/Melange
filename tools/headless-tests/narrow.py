# Narrow mini visualizer windows: the header bar must fit, or the
# visualizer under it is laid out at the header's width and its right
# side gets cut off (reported: a 125 px VU meter's Needle dials cut in
# half). Every width from 100 to 300 px, a few kinds.
import gi, os, sys, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk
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
KINDS = ["vu", "peak", "spectrum", "oscilloscope"]
WIDTHS = list(range(100, 301, 10)) + [400]
def run(win):
    print("decoration layout:", Gtk.Settings.get_default().get_property("gtk-decoration-layout"), flush=True)
    queue = list(KINDS)
    def next_kind():
        if not queue:
            print("errors", len(errors), errors[:1], flush=True)
            print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
        kind = queue.pop(0)
        win.lookup_action(W.AUX_WINDOW_ACTIONS[kind]).change_state(GLib.Variant("b", True))
        aw = win.aux_windows[kind]; widths = list(WIDTHS); bad = []
        def step():
            if not widths:
                check(f"{kind}: visualizer fits the window at every width 100-300 px", not bad, " ".join(bad))
                close_button = aw.header.get_decoration_layout()
                win.lookup_action(W.AUX_WINDOW_ACTIONS[kind]).change_state(GLib.Variant("b", False))
                GLib.timeout_add(300, next_kind); return False
            w = widths.pop(0); aw.set_default_size(w, 300)
            def measure():
                area = aw.drawing_area.get_width(); window = aw.get_width()
                if area > window: bad.append(f"{window}px->{area}px")
                step(); return False
            GLib.timeout_add(250, measure); return False
        GLib.timeout_add(800, step)
        return False
    GLib.timeout_add(500, next_kind)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
