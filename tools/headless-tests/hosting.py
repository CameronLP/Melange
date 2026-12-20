# Show in One Window (mini_grid.py), Main Window Shows and Layouts
# (window.py), and the canvas lending behind them (mini_hosting.py).
# Run like the other headless scripts (see README.md).
import gi, os, json, math, time, gc, weakref, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange import window as W

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
fails = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        fails.append(label)


def pump(seconds=0.2):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.005)


def feed(win, seconds=0.5):
    """Music-ish audio through each open window, as the forwarder does."""
    for c in range(int(seconds * 44100 / 1024)):
        left = [0.5 * math.sin(2 * math.pi * 80 * (c * 1024 + i) / 44100) for i in range(1024)]
        for aux in list(win.aux_windows.values()):
            aux.push_audio(left, left)
        pump(0.02)


def action_on(win, kind):
    return win.lookup_action(W.AUX_WINDOW_ACTIONS[kind]).get_state().get_boolean()


def run(win):
    try:
        tests(win)
    except Exception:
        traceback.print_exc()
        fails.append("exception")
    print(f"SUMMARY {'all passed' if not fails else str(len(fails)) + ' failed: ' + ', '.join(fails)}", flush=True)
    os._exit(0)


def tests(win):
    # --- Show in One Window ---
    win.mini_together_row.set_active(True); pump()
    for kind in ("spectrum", "tunnel", "vu"):
        win.set_mini_open(kind, True)
    pump(0.5)
    grid = win.mini_grid
    check("together: the open mini visualizers share one window",
          grid is not None and sorted(grid.kinds()) == ["spectrum", "tunnel", "vu"] and grid.get_mapped())
    check("together: their own windows stay hidden",
          not any(win.aux_windows[k].get_visible() for k in ("spectrum", "tunnel", "vu")))
    before = {k: win.aux_windows[k].frames_drawn for k in ("spectrum", "tunnel", "vu")}
    feed(win, 0.6)
    after = {k: win.aux_windows[k].frames_drawn for k in ("spectrum", "tunnel", "vu")}
    check("together: each cell draws the music", all(after[k] > before[k] + 3 for k in before), f"{before} -> {after}")
    check("together: tiled in more than one column", grid.columns >= 2, f"{grid.columns} columns")

    aux = win.aux_windows["vu"]
    aux.on_context_menu_pressed(None, 1, 10, 10); pump()
    model = aux.context_menu.get_menu_model()
    targets = [model.get_item_attribute_value(i, "action").get_string() for i in range(model.get_n_items())]
    check("together: the right-click menu acts on the mini visualizer (mini.*)",
          all(t.startswith("mini.") for t in targets) and "mini.close-hosted" in targets, str(targets))
    aux.context_menu.popdown()
    aux.hosted_content.activate_action("mini.show-settings", None); pump(0.4)
    dialog = aux.settings_dialog
    check("together: Settings opens over the grid window",
          dialog is not None and dialog.get_root() is grid, f"{dialog and dialog.get_root()}")
    if dialog is not None:
        dialog.close(); pump(0.4)

    vu_ref = weakref.ref(aux)
    aux.hosted_content.activate_action("mini.close-hosted", None); aux = None; pump(0.5)
    check("together: Close in the menu removes it and turns its switch off",
          "vu" not in grid.kinds() and "vu" not in win.aux_windows and not action_on(win, "vu"))
    gc.collect(); pump(0.3); gc.collect()
    check("together: a closed hosted window is freed", vu_ref() is None or not vu_ref().__dict__)

    win.set_mini_open("tunnel", False); pump(0.3)
    check("together: its switch off removes the cell", grid.kinds() == ["spectrum"])

    win.set_mini_open("radial", True); pump(0.3)
    win.mini_together_row.set_active(False); pump(0.5)
    spectrum, radial = win.aux_windows["spectrum"], win.aux_windows["radial"]
    check("separate again: each goes back to its own window, canvas and all",
          win.mini_grid is None and spectrum.get_visible() and radial.get_visible()
          and spectrum.toolbar_view.get_content() is not None and not spectrum.is_hosted())
    before = spectrum.frames_drawn; feed(win, 0.4)
    check("separate again: still drawing", spectrum.frames_drawn > before + 3)

    win.mini_together_row.set_active(True); pump(0.5)
    grid = win.mini_grid
    check("together again: open windows move into the grid", grid is not None and sorted(grid.kinds()) == ["radial", "spectrum"]
          and not spectrum.get_visible())
    grid.close(); pump(0.5)
    check("closing the grid window closes what's in it",
          not action_on(win, "spectrum") and not action_on(win, "radial") and not [s for s in win.aux_windows if s != "main"])
    win.mini_together_row.set_active(False); pump()

    # --- Main Window Shows ---
    choices = [k for k, _ in win.main_view_choices()]
    win.main_view_row.set_selected(choices.index("tunnel")); pump(0.5)
    main = win.aux_windows.get("main")
    check("main view: the chosen mini visualizer fills the main window",
          main is not None and main.kind == "tunnel" and win.main_view_cell.get_visible() and main.is_hosted())
    if win.projectm_view is not None:
        check("main view: projectM is paused and hidden", not win.projectm_view.get_visible())
    check("main view: the preset arrows hide", not win.prev_arrow_button.get_visible())
    before = main.frames_drawn; feed(win, 0.6)
    check("main view: it draws the music", main.frames_drawn > before + 3, f"{before} -> {main.frames_drawn}")

    win.set_mini_open("tunnel", True); pump(0.4)
    mini = win.aux_windows["tunnel"]
    check("main view and a mini of the same kind are separate", mini is not main and win.aux_windows["main"] is main)
    win.set_mini_open("tunnel", False); pump(0.4)
    check("closing that mini leaves the main view alone", win.aux_windows.get("main") is main and win.main_view_kind == "tunnel")

    win.main_view_row.set_selected(choices.index("chroma")); pump(0.4)
    check("main view: switching kinds replaces it", win.aux_windows["main"].kind == "chroma" and win.main_view_kind == "chroma")
    win.aux_windows["main"].hosted_content.activate_action("mini.close-hosted", None); pump(0.5)
    check("main view: Close in its menu goes back to the main visualizer",
          win.main_view_kind is None and "main" not in win.aux_windows and win.main_view_row.get_selected() == 0
          and not win.main_view_cell.get_visible())
    if win.projectm_view is not None:
        check("main view: projectM comes back", win.projectm_view.get_visible())

    # --- Layouts ---
    win.set_mini_open("vu", True); win.set_mini_open("rings", True); pump(0.4)
    win.aux_windows["vu"].set_default_size(300, 180)
    win.main_view_row.set_selected(choices.index("radial")); pump(0.3)
    win.save_layout("Evening"); pump()
    saved = win.layouts.get("Evening")
    check("layouts: saving records what's open, sizes and the main view",
          saved is not None and sorted(saved["kinds"]) == ["rings", "vu"] and saved["sizes"]["vu"] == [300, 180]
          and saved["main_view"] == "radial" and saved["together"] is False, str(saved))
    check("layouts: a row appears for it", any(r.get_title() == "Evening" for r in win.layout_rows))

    win.set_mini_open("vu", False); win.set_mini_open("rings", False); win.set_mini_open("tuner", True)
    win.main_view_row.set_selected(0); pump(0.4)
    win.apply_layout("Evening"); pump(0.5)
    open_now = sorted(s for s in win.aux_windows if s != "main")
    check("layouts: applying puts it back exactly",
          open_now == ["rings", "vu"] and win.aux_windows["vu"].get_default_size() == (300, 180)
          and win.main_view_kind == "radial" and not action_on(win, "tuner"), f"{open_now}, main {win.main_view_kind}")

    win.save_settings()
    data = json.load(open(win.settings_file_path()))
    check("layouts: saved with the settings", "Evening" in data.get("layouts", {}) and data.get("main_view") == "radial")
    win.delete_layout("Evening"); pump()
    check("layouts: deleting removes it", "Evening" not in win.layouts and not any(r.get_title() == "Evening" for r in win.layout_rows))


app.connect_after("activate", lambda a: GLib.timeout_add(400, run, a.get_active_window()))
app.run([])
