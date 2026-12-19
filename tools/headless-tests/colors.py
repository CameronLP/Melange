# Mini visualizer color settings in the settings dialog: which rows each
# Color Style / Gradient / Palette shows, the Colors group layout, the
# render-time color_mode override, and the migration of the old single
# "Color Mode" setting (and heatmap "Main Visualizer" palettes).
import gi, os, json, math, random, sys, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Adw
import cairo
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
# These checks draw through the Cairo code path (GL is the default).
if not os.environ.get("MELANGE_MINI_RENDERER"):
    os.environ["MELANGE_MINI_RENDERER"] = "cairo"
from melange.main import MelangeApplication
from melange import aux_window as A
from melange import kind_settings as K
errors = []
sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
def pump(n=5):
    for _ in range(n): GLib.MainContext.default().iteration(False)
def opened(win, kind):
    aw = A.AuxVisualizerWindow(win, kind); aw.present(); pump(20)
    aw.open_settings_dialog(); pump(20)
    return aw
def groups(aw):
    page = aw.settings_dialog.get_child().get_content()
    return [w.get_title() for w in aw.iter_widgets(page) if isinstance(w, Adw.PreferencesGroup) and w.get_title()]
def color_rows(aw):
    # the visible rows of the Colors group, in order, by attribute
    page = aw.settings_dialog.get_child().get_content()
    group = next(w for w in aw.iter_widgets(page) if isinstance(w, Adw.PreferencesGroup) and w.get_title() == "Colors")
    by_row = {id(r): a for a, r in aw.settings_rows.items()}
    return [by_row[id(w)] for w in aw.iter_widgets(group) if id(w) in by_row and w.get_visible()]
def pick(aw, attr, key, choices):
    dd = next(w for w in aw.iter_widgets(aw.settings_rows[attr]) if isinstance(w, Gtk.DropDown))
    dd.set_selected([k for k, _ in choices].index(key)); pump(2)
STYLES = [("solid", "Solid"), ("classic", "Classic"), ("gradient", "Gradient")]
def sig(): return [math.sin(i * 0.05) * 0.7 + random.uniform(-0.1, 0.1) for i in range(2048)]
def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known: return True
    sp = opened(win, "spectrum")
    g = groups(sp)
    check("spectrum groups: Display, Colors, Peak Hold, Background, Window", g == ["Display", "Colors", "Peak Hold", "Background", "Window"], str(g))
    check("no 'Color Mode' row, no 'Main Visualizer' gradient", "color_mode" not in sp.settings_rows
          and all(k not in ("main", "main-solid") for k, _ in K.GRADIENT_CHOICES))
    pick(sp, "color_style", "solid", STYLES)
    check("Solid: Style, Color, Match", color_rows(sp) == ["color_style", "color", "color_sync"], str(color_rows(sp)))
    pick(sp, "color_style", "classic", STYLES)
    check("Classic (spectrum): Style, Match", color_rows(sp) == ["color_style", "color_sync"], str(color_rows(sp)))
    pick(sp, "color_style", "gradient", STYLES)
    pick(sp, "line_gradient", "fire", K.GRADIENT_CHOICES)
    check("Gradient: Style, Gradient, Direction, Reverse, Match", color_rows(sp) ==
          ["color_style", "line_gradient", "spectrum_gradient_direction", "reverse_colors", "color_sync"], str(color_rows(sp)))
    pick(sp, "line_gradient", "gradient", K.GRADIENT_CHOICES)
    check("Custom gradient adds Low/High Color", color_rows(sp) ==
          ["color_style", "line_gradient", "spectrum_gradient_direction", "line_color_lo", "line_color_hi", "reverse_colors", "color_sync"], str(color_rows(sp)))
    check("Background is its own group, not in Colors", "background_mode" not in color_rows(sp) and "Background" in groups(sp))
    # line-kind Custom gradient renders through lo/hi, and the override is undone after a draw
    sp.show_labels = False
    for _ in range(4): sp.push_audio(sig(), sig())
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 120); cr = cairo.Context(surf); sp.on_draw(sp.drawing_area, cr, 300, 120); surf.write_to_png(f"{OUT}/custom-line.png")
    check("color_mode back to derived after a draw", sp._color_mode_override is None and sp.color_mode == "gradient", f"{sp._color_mode_override} {sp.color_mode}")
    vu = opened(win, "vu")
    pick(vu, "vu_style", "needle", K.VU_STYLE_CHOICES); pick(vu, "color_style", "classic", STYLES)
    check("VU Needle + Classic shows Color (the needle's)", "color" in color_rows(vu), str(color_rows(vu)))
    pick(vu, "vu_style", "bars", K.VU_STYLE_CHOICES)
    check("VU Bars + Classic hides Color", "color" not in color_rows(vu), str(color_rows(vu)))
    sg = opened(win, "spectrogram")
    check("Spectrogram: Palette (no Style), Ceiling, Reverse, Match", color_rows(sg) ==
          ["spectrogram_palette", "spectrogram_color_ceiling", "reverse_colors", "color_sync"], str(color_rows(sg)))
    pick(sg, "spectrogram_palette", "gradient", K.GRADIENT_CHOICES)
    check("Spectrogram Custom palette adds Low/High Color", color_rows(sg) ==
          ["spectrogram_palette", "spectrogram_color_lo", "spectrogram_color_hi", "spectrogram_color_ceiling", "reverse_colors", "color_sync"], str(color_rows(sg)))
    for w in (sp, vu, sg): w.settings_dialog.close(); pump(5); w.close()
    pump(10)
    # migration from the old single Color Mode
    path = f"{OUT}/config/melange/mini_visualizers.json"; os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump({"xy": {"color_mode": "fire"}, "vectorscope": {"color_mode": "main"}, "oscilloscope": {"color_mode": "main-solid"},
               "peak": {"color_mode": "classic"}, "spectrogram": {"spectrogram_palette": "main"}, "waterfall": {"waterfall_palette": "ocean"}}, open(path, "w"))
    m = {k: A.AuxVisualizerWindow(win, k) for k in ("xy", "vectorscope", "oscilloscope", "peak", "spectrogram", "waterfall")}
    check("old palette Color Mode → Gradient = that palette", m["xy"].color_style == "gradient" and m["xy"].line_gradient == "fire")
    check("old Main Visualizer Gradient → Gradient + Match 100%", m["vectorscope"].color_style == "gradient" and m["vectorscope"].color_sync == 1.0)
    check("old Main Visualizer Color → Solid + Match 100%", m["oscilloscope"].color_style == "solid" and m["oscilloscope"].color_sync == 1.0)
    check("old Classic stays Classic", m["peak"].color_style == "classic")
    check("old heatmap Main Visualizer → Rainbow + Match 100%", m["spectrogram"].spectrogram_palette == "rainbow" and m["spectrogram"].color_sync == 1.0)
    check("other heatmap palettes unchanged", m["waterfall"].waterfall_palette == "ocean" and m["waterfall"].color_sync == 0.0)
    for w in m.values(): w.close()
    pump(10)
    # 3D Terrain was merged into 3D Waterfall: its settings carry over
    # until Waterfall has its own, and the old section goes on save.
    json.dump({"terrain": {"terrain_palette": "magma", "terrain_zoom": 1.5, "terrain_auto_rotate": True,
                           "window_size": [600, 400], "background_mode": "plain"}}, open(path, "w"))
    wf = A.AuxVisualizerWindow(win, "waterfall")
    check("Terrain settings migrate to Waterfall", wf.waterfall_palette == "magma" and wf.waterfall_zoom == 1.5
          and wf.waterfall_auto_rotate and wf.get_default_size() == (600, 400),
          f"{wf.waterfall_palette} {wf.waterfall_zoom} {wf.waterfall_auto_rotate} {wf.get_default_size()}")
    wf.save_settings()
    saved = json.load(open(path))
    check("saving Waterfall drops the old Terrain section", "terrain" not in saved and saved["waterfall"]["waterfall_palette"] == "magma", str(list(saved)))
    json.dump({"terrain": {"terrain_palette": "magma"}, "waterfall": {"waterfall_palette": "ocean"}}, open(path, "w"))
    wf2 = A.AuxVisualizerWindow(win, "waterfall")
    check("Waterfall's own settings win over Terrain's", wf2.waterfall_palette == "ocean")
    for w in (wf, wf2): w.close()
    pump(10)
    check("no exceptions", not errors, errors[0][-600:] if errors else "")
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
