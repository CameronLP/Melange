# Mini visualizer Background setting: the six choices, what each paints,
# the dialog's Background dropdown and Background Color row, and the
# migration of retired modes (Black, Frosted, Match Theme, Main Adaptive).
import gi, os, json, sys, traceback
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
from melange import mini_visualizer_base as B
errors = []
sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
def pump(n=5):
    for _ in range(n): GLib.MainContext.default().iteration(False)
def corner(aw):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 120); cr = cairo.Context(surf); aw.on_draw(aw.drawing_area, cr, 200, 120); surf.flush()
    d = surf.get_data(); return d[2], d[1], d[0], d[3]
def rgb255(t): return tuple(round(x * 255) for x in t)
def near(a, b, tol=2): return all(abs(x - y) <= tol for x, y in zip(a, b))
def dropdown(aw, attr):
    return next(w for w in aw.iter_widgets(aw.settings_rows[attr]) if isinstance(w, Gtk.DropDown))
def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known: return True
    keys = [k for k, _ in A.BACKGROUND_CHOICES]
    check("Background choices: System Theme, Light, Dark, Color, Main Visualizer, Transparent",
          [l for _, l in A.BACKGROUND_CHOICES] == ["System Theme", "Light", "Dark", "Color", "Main Visualizer", "Transparent"],
          str(A.BACKGROUND_CHOICES))
    dark_ui = Adw.StyleManager.get_default().get_dark()
    sp = A.AuxVisualizerWindow(win, "spectrum"); sp.show_labels = False; sp.present(); pump(20)
    check("default: System Theme, the theme's canvas shade", sp.background_mode == "system"
          and near(corner(sp)[:3], rgb255(B.BACKGROUND_DARK_RGB if dark_ui else B.BACKGROUND_LIGHT_RGB)), str(corner(sp)))
    sp.open_settings_dialog(); pump(20)
    rows = sp.settings_rows
    check("dialog has Background and Background Color rows", "background_mode" in rows and "background_color" in rows)
    check("no Opacity / Glass rows left", not any(k in rows for k in ("background_opacity", "glass_finish")))
    check("Background Color hidden for System Theme", not rows["background_color"].get_visible())
    dd = dropdown(sp, "background_mode")
    dd.set_selected(keys.index("light")); pump(2)
    check("Light paints the light canvas", sp.background_mode == "light" and near(corner(sp)[:3], rgb255(B.BACKGROUND_LIGHT_RGB)), str(corner(sp)))
    dd.set_selected(keys.index("dark")); pump(2)
    check("Dark paints the dark canvas", sp.background_mode == "dark" and near(corner(sp)[:3], rgb255(B.BACKGROUND_DARK_RGB)), str(corner(sp)))
    dd.set_selected(keys.index("custom")); pump(2)
    check("Color shows Background Color", sp.background_mode == "custom" and rows["background_color"].get_visible())
    sp.background_color.parse("#336699")
    check("Color uses the picked color", corner(sp) == (0x33, 0x66, 0x99, 255), str(corner(sp)))
    frame = bytearray()
    for i in range(1024): frame += bytes([200, 60, 20, 255]) if i % 2 else bytes([60, 10, 120, 255])
    for _ in range(25): A.update_main_visualizer_palette(bytes(frame))
    dd.set_selected(keys.index("main")); pump(2)
    base = B.palette_color("main", 0.0)
    want = rgb255(tuple(c * 0.55 for c in base) if dark_ui else tuple(0.80 + c * 0.16 for c in base))
    c = corner(sp)
    check("Main Visualizer: tinted by its darkest color", sp.background_mode == "main" and near(c[:3], want) and c[3] == 255, f"{c} vs {want}")
    check("…Background Color hidden", not rows["background_color"].get_visible())
    dd.set_selected(keys.index("transparent")); pump(2); c = corner(sp)
    check("Transparent: see-through, window class on", c[3] == 0 and sp.has_css_class("transparency-active"), str(c))
    dd.set_selected(keys.index("custom")); pump(2)
    check("back to Color: solid, class off", corner(sp)[3] == 255 and not sp.has_css_class("transparency-active"))
    sp.settings_dialog.close(); pump(10); sp.close(); pump(10)
    # migration of retired modes
    path = f"{OUT}/config/melange/mini_visualizers.json"; os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump({"vu": {"background_mode": "black"}, "xy": {"background_mode": "frosted", "background_opacity": 0.4, "glass_finish": True},
               "peak": {"background_mode": "theme"}, "oscilloscope": {"background_mode": "transparent"},
               "vectorscope": {"background_mode": "main-adaptive"}}, open(path, "w"))
    m = {k: A.AuxVisualizerWindow(win, k) for k in ("vu", "xy", "peak", "oscilloscope", "vectorscope")}
    check("old Black → Dark", m["vu"].background_mode == "dark", m["vu"].background_mode)
    check("old Frosted → Main Visualizer (opacity/glass dropped)", m["xy"].background_mode == "main" and not hasattr(m["xy"], "glass_finish"))
    check("old Main Adaptive → Main Visualizer", m["vectorscope"].background_mode == "main")
    check("old Match Theme → Color in the theme shade", m["peak"].background_mode == "custom"
          and near(rgb255((m["peak"].background_color.red, m["peak"].background_color.green, m["peak"].background_color.blue)), rgb255(m["peak"].theme_background_rgb())))
    check("Transparent kept", m["oscilloscope"].background_mode == "transparent")
    for w in m.values(): w.close()
    pump(10)
    check("no exceptions", not errors, errors[0][-500:] if errors else "")
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
