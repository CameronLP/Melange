# The mini visualizer settings dialog: the title-bar Settings button
# opens and closes it, Escape and the right-click menu work, it attaches
# as a bottom sheet to a large window and floats free of a small one (and
# switches when the window is resized), and closing drops its content.
import gi, os, sys, time, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Adw, Gdk
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange import aux_window as A
errors = []
sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
def pump(n=20):
    for _ in range(n): GLib.MainContext.default().iteration(False)
def settle(aw, w, h):
    aw.set_default_size(w, h); aw.present()
    # the compositor answers a resize asynchronously: give it real time
    for _ in range(300):
        pump(5); time.sleep(0.01)
        if aw.get_width() == w and aw.get_height() == h: return
def wait_dialog(aw, floating):
    # the switch closes the old dialog, then reopens on idle once it's gone
    for _ in range(300):
        pump(5); time.sleep(0.01)
        if aw.settings_dialog is not None and aw._settings_dialog_floating == floating: return
def press_escape(dialog):
    for c in list(dialog.observe_controllers()):
        if isinstance(c, Gtk.EventControllerKey):
            c.emit("key-pressed", Gdk.KEY_Escape, 0, 0)
def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known: return True
    aw = A.AuxVisualizerWindow(win, "spectrum"); settle(aw, 600, 400)
    check("starts closed", aw.settings_dialog is None)
    check("Settings button is in the title bar", aw.settings_button.get_ancestor(Adw.HeaderBar) is aw.header)
    aw.settings_button.emit("clicked"); pump()
    d = aw.settings_dialog
    check("button opens the dialog", d is not None and d.get_title() == "Spectrum Settings", d and d.get_title())
    check("large window: attached bottom sheet", d is not None and d.get_presentation_mode() == Adw.DialogPresentationMode.BOTTOM_SHEET
          and not aw._settings_dialog_floating, d and d.get_presentation_mode())
    check("dialog holds the settings page", d is not None and isinstance(d.get_child().get_content(), Adw.PreferencesPage))
    aw.settings_button.emit("clicked"); pump()
    check("button again closes it", aw.settings_dialog is None)
    check("closing drops the dialog's content", d.get_child() is None)
    aw.settings_button.emit("clicked"); pump()
    press_escape(aw.settings_dialog); pump()
    check("Escape closes it", aw.settings_dialog is None)
    aw.activate_action("win.show-settings", None); pump()
    check("right-click menu's Settings opens it", aw.settings_dialog is not None)
    # shrink below 360x240: the dialog pops out to float free
    settle(aw, 300, 200); wait_dialog(aw, True)
    d = aw.settings_dialog
    check("small window: dialog floats", d is not None and aw._settings_dialog_floating
          and d.get_presentation_mode() == Adw.DialogPresentationMode.FLOATING, f"{aw.get_width()}x{aw.get_height()}")
    settle(aw, 600, 400); wait_dialog(aw, False)
    d = aw.settings_dialog
    check("grown again: back to an attached sheet", d is not None and not aw._settings_dialog_floating
          and d.get_presentation_mode() == Adw.DialogPresentationMode.BOTTOM_SHEET, f"{aw.get_width()}x{aw.get_height()}")
    check("one dialog after the switches", sum(isinstance(w, Adw.Dialog) for w in Gtk.Window.list_toplevels()) <= 1
          and aw.settings_dialog is d)
    d.close(); pump()
    small = A.AuxVisualizerWindow(win, "vu"); settle(small, 300, 200)
    small.settings_button.emit("clicked"); pump()
    check("opened from a small window: floats", small.settings_dialog is not None and small._settings_dialog_floating)
    small.settings_dialog.close(); pump(); small.close(); aw.close(); pump()
    check("no exceptions", not errors, errors[0][-500:] if errors else "")
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
