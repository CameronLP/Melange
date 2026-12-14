# Every control in every mini visualizer kind's settings dialog, driven to
# its extremes while audio is fed, plus Escape/reopen and extreme window
# sizes. Any exception is reported (with the control it came from).
import gi, os, sys, time, random, traceback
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
def walk(w):
    out = [w]; c = w.get_first_child()
    while c: out += walk(c); c = c.get_next_sibling()
    return out
def label_for(w):
    p = w
    while p is not None:
        if isinstance(p, Adw.PreferencesRow): return p.get_title()
        p = p.get_parent()
    return "?"
def pump(n=5):
    for _ in range(n): GLib.MainContext.default().iteration(False)
def wait(sec):
    # real time, not just iterations: lets a dialog's close animation end
    end = time.monotonic() + sec
    while time.monotonic() < end: pump(2); time.sleep(0.005)
def press_escape(dialog):
    for c in list(dialog.observe_controllers()):
        if isinstance(c, Gtk.EventControllerKey):
            c.emit("key-pressed", Gdk.KEY_Escape, 0, 0)
def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known: return True
    data = [random.uniform(-0.6, 0.6) for _ in range(2048)]
    total = 0
    for kind in A.AUX_WINDOW_TITLES:
        t0 = time.time(); print("START", kind, flush=True)
        aw = A.AuxVisualizerWindow(win, kind); aw.set_default_size(600, 400); aw.present(); pump(20)
        def feed():
            try: aw.push_audio(data, data[::-1])
            except Exception: errors.append(f"[{kind}] push_audio\n" + traceback.format_exc())
            pump(3)
        feed()
        aw.open_settings_dialog(); pump(20)
        if aw.settings_dialog is None:
            errors.append(f"[{kind}] dialog did not open"); aw.close(); continue
        page = aw.settings_dialog.get_child().get_content()
        n = 0
        for w in walk(page):
            lab = label_for(w); before = len(errors)
            try:
                if isinstance(w, Gtk.Switch):
                    w.set_active(not w.get_active()); feed(); w.set_active(not w.get_active()); feed(); n += 1
                elif isinstance(w, Gtk.Scale):
                    a = w.get_adjustment(); v = a.get_value()
                    for x in (a.get_lower(), a.get_upper(), v): a.set_value(x); feed()
                    n += 1
                elif isinstance(w, Gtk.DropDown):
                    s = w.get_selected()
                    for i in range(w.get_model().get_n_items()): w.set_selected(i); feed()
                    w.set_selected(s); feed(); n += 1
                elif isinstance(w, Gtk.ColorDialogButton):
                    c = Gdk.RGBA(); c.parse("#123456"); w.set_rgba(c); feed(); n += 1
                elif isinstance(w, Gtk.Button) and not isinstance(w, Gtk.MenuButton) and w.get_label():
                    w.emit("clicked"); feed(); n += 1
            except Exception:
                errors.append(f"[{kind}] {lab}\n" + traceback.format_exc())
            for e in errors[before:]:
                print(f"ERROR in {kind} / {lab}: {e.strip().splitlines()[-1]}", flush=True)
        if n == 0: errors.append(f"[{kind}] no controls found in the dialog")
        total += n
        # Paced like a person (wait for each close to finish): closing,
        # reopening and closing again within milliseconds, then shrinking
        # the window, can segfault inside libadwaita - see
        # dialog_close_race.py and TODO.md.
        press_escape(aw.settings_dialog); wait(0.5)
        if aw.settings_dialog is not None: errors.append(f"[{kind}] Esc did not close the dialog")
        aw.settings_button.emit("clicked"); wait(0.3)
        if aw.settings_dialog is None: errors.append(f"[{kind}] reopen failed")
        else: aw.settings_dialog.close(); wait(0.5)
        for size in ((120, 80), (900, 600)):
            aw.set_default_size(*size); pump(10); feed()
        print(f"{kind}: {n} controls exercised in {time.time() - t0:.1f}s", flush=True)
        aw.close(); pump(10)
    print(f"TOTAL CONTROLS {total}", flush=True)
    for e in errors[:6]: print("----\n" + e)
    print("SUMMARY", f"{len(errors)} errors", flush=True)
    os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
