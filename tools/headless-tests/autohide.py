# Auto-hide: once the pointer has gone idle and a header bar has hidden,
# a small synthetic motion event (GTK sends these when the layout under
# the pointer changes) must not bring it back; real movement must. The
# main window in fullscreen, then a maximized mirror window. Can't move a real pointer headless, so this calls
# the motion handlers directly.
import gi, os, sys, traceback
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
def run(win):
    win.fullscreen()
    def moved():
        win.pointer_over_visualizer = True
        hider = win.cursor_hider
        # Real movement over the visualizer, then rest.
        hider.on_motion(None, 500, 500); win.mouse_move(None, 500, 500)
        check("moving reveals the header bar", win.toolbar_view.get_reveal_top_bars())
        GLib.timeout_add(int(hider.IDLE_SECONDS * 1000) + 500, idle)
        return False
    def idle():
        check("at rest: pointer hidden", win.cursor_hider.hidden)
        check("at rest: header bar hidden", not win.toolbar_view.get_reveal_top_bars())
        # The layout changed under the pointer: GTK's small synthetic event.
        win.cursor_hider.on_motion(None, 502, 501); win.mouse_move(None, 502, 501)
        check("a 2 px synthetic event keeps the pointer hidden", win.cursor_hider.hidden)
        check("a 2 px synthetic event keeps the header bar hidden", not win.toolbar_view.get_reveal_top_bars())
        win.cursor_hider.on_motion(None, 512, 501); win.mouse_move(None, 512, 501)
        check("real movement brings both back", not win.cursor_hider.hidden and win.toolbar_view.get_reveal_top_bars())
        win.unfullscreen()
        mirror_test()
    # A maximized mirror window with the pointer resting on it: its header
    # bar used to hide and come back every few seconds, forever.
    def mirror_test():
        win.new_mirror_window_clicked(None, None)
        m = win.mirror_windows[-1]; m.maximize()
        def moved():
            m.mouse_move(None, 400, 300)
            check("mirror: moving reveals its header bar", m.toolbar_view.get_reveal_top_bars())
            GLib.timeout_add(3600, hidden)
            return False
        def hidden():
            check("mirror: at rest, its header bar hides", not m.toolbar_view.get_reveal_top_bars())
            # The synthetic event GTK sends for that layout change.
            m.mouse_move(None, 400, 300); m.mouse_move(None, 401, 302)
            check("mirror: synthetic events keep it hidden", not m.toolbar_view.get_reveal_top_bars())
            m.mouse_move(None, 420, 300)
            check("mirror: real movement brings it back", m.toolbar_view.get_reveal_top_bars())
            print("errors", len(errors), errors[:1], flush=True)
            print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
        GLib.timeout_add(1500, moved)
    GLib.timeout_add(1500, moved)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
