# Toolbar auto-hide timers don't outlive a closed mirror or mini
# visualizer. Closing clears the window's __dict__ (destroy_and_dispose);
# a hide_timer that fired afterwards raised "AttributeError: ... has no
# attribute 'mouse_over_toolbar'". Two ways one survived the close:
# toolbar_leave replaced a running timer without removing it (so close
# only cancelled the newest), and destroy() itself unmapping the window
# sent the header bar a "leave" that armed a new one.
import gi, os, sys, time, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk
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
def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end: GLib.MainContext.default().iteration(False); time.sleep(0.001)
def alive(source_id):
    source = GLib.MainContext.default().find_source_by_id(source_id) if source_id else None
    return source is not None and not source.is_destroyed()
def exercise(label, window):
    window.present(); pump(1)
    # Motion arms a timer; leaving the header used to arm a second one
    # over it, leaving the first running and unreachable.
    window.mouse_move(None, 10, 10); first = window.hide_timer
    window.toolbar_leave(None)
    check(f"{label}: leave replaces the motion timer", not alive(first) and alive(window.hide_timer))
    # The header "leave" destroy() can send, after close cancelled the
    # timers: simulated by leaving once the close has started.
    window.close()
    window.toolbar_leave(None); late = window.hide_timer
    pump(0.5)
    check(f"{label}: window disposed", not window.__dict__)
    check(f"{label}: no timer left after close", not alive(late))
    before = len(errors)
    pump(4)   # past the 3 s hide delay
    check(f"{label}: nothing fires on the closed window", len(errors) == before,
          errors[before][-400:] if len(errors) > before else "")
def run():
    win = app.props.active_window
    win.set_default_size(960, 540); pump(2)
    win.new_mirror_window_clicked(None, None); pump(1)
    exercise("mirror", win.mirror_windows[-1])
    aux = A.AuxVisualizerWindow(win, "spectrum"); aux.set_default_size(600, 400)
    exercise("mini visualizer", aux)
def go():
    try: run()
    except Exception: errors.append(traceback.format_exc())
    check("no exceptions", not errors, errors[0][-600:] if errors else "")
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(500, lambda: (go(), False)[1]))
app.run([])
