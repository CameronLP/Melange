# KNOWN CRASH REPRO (not a pass/fail test; see TODO.md). A mini
# visualizer's settings dialog closed with Escape, reopened and closed
# again within milliseconds (so the first close animation is still
# running), followed by an instant shrink to 120x80, segfaults inside
# libadwaita (adw_breakpoint_transition, under adw_dialog_host_size_
# allocate). Melange's own breakpoints are not needed for it: it still
# crashes with them removed. Crashes in about 2 of 3 runs of 15 rounds;
# prints SUMMARY only if it survives. Pre-existing (also on 8c7ad34).
import faulthandler, sys; faulthandler.enable(sys.stderr)
import gi, os, random
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Gdk
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange import aux_window as A
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
def pump(n=5):
    for _ in range(n): GLib.MainContext.default().iteration(False)
def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known: return True
    data = [random.uniform(-0.6, 0.6) for _ in range(2048)]
    for rnd in range(15):
        print("round", rnd, flush=True)
        aw = A.AuxVisualizerWindow(win, "oscilloscope"); aw.set_default_size(600, 400); aw.present(); pump(20)
        aw.open_settings_dialog(); pump(20)
        for _ in range(40): aw.push_audio(data, data); pump(3)
        for c in list(aw.settings_dialog.observe_controllers()):
            if isinstance(c, Gtk.EventControllerKey): c.emit("key-pressed", Gdk.KEY_Escape, 0, 0)
        pump(10)
        aw.settings_button.emit("clicked"); pump(10)
        if aw.settings_dialog is not None: aw.settings_dialog.close(); pump(10)
        for size in ((120, 80), (900, 600)):
            aw.set_default_size(*size); pump(10); aw.push_audio(data, data); pump(3)
        aw.close(); pump(10)
    print("SUMMARY survived 15 rounds", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
