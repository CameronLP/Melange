# Mirror windows keep playing while the main window is hidden. GNOME
# stops a minimized/covered window's frame clock, so the main view's
# GLArea stops rendering and a mirror showing it (WidgetPaintable) would
# freeze; the mirror then shows frames the view renders for it
# (render_detached). Checks: live frames while hidden, the image the
# right way up (a paused frame matches what the live view showed),
# buffers recycled, nothing rendered once no mirror needs it, and the
# switch back when the main window is visible again.
import gi, os, sys, time, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Gdk, Graphene
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
errors = []
sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end: GLib.MainContext.default().iteration(False); time.sleep(0.001)
def pixels(texture):
    data, stride = Gdk.TextureDownloader.new(texture).download_bytes()
    return texture.get_width(), texture.get_height(), stride, data.get_data()
def sample_diff(a, b, grid=12):
    # max channel difference over a grid of points (same-size images)
    w, h, stride, da = a; _, _, stride_b, db = b
    worst = 0
    for gy in range(grid):
        for gx in range(grid):
            x, y = (gx * 2 + 1) * w // (grid * 2), (gy * 2 + 1) * h // (grid * 2)
            i, j = y * stride + x * 4, y * stride_b + x * 4
            worst = max(worst, max(abs(da[i + k] - db[j + k]) for k in range(3)))
    return worst
def go():
    try: run()
    except Exception: errors.append(traceback.format_exc())
    check("no exceptions", not errors, errors[0][-600:] if errors else "")
    print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
def run():
    win = app.props.active_window; view = win.projectm_view
    renders = [0]; orig = view.render_projectm_into
    def counting(fb): renders[0] += 1; return orig(fb)
    view.render_projectm_into = counting
    def fps(sec):
        renders[0] = 0; t0 = time.monotonic(); pump(sec); return renders[0] / (time.monotonic() - t0)
    win.set_default_size(960, 540); pump(2)
    win.new_mirror_window_clicked(None, None); pump(1)
    mirror = win.mirror_windows[-1]; mirror.set_default_size(640, 360); mirror.present(); pump(2)
    check("visible: mirror shows the live view", isinstance(mirror.picture.get_paintable(), Gtk.WidgetPaintable) and not view.frames_stalled())
    rate = fps(2)
    check("visible: main renders at the cap", rate > 50, f"{rate:.1f} fps")

    # Covered: a maximized window over the main one, the mirror on top
    # (one virtual monitor here). Paused, so the frames can be compared.
    win.lookup_action("pause").change_state(GLib.Variant("b", True)); pump(1)
    node = (lambda s: (Gtk.WidgetPaintable.new(view).snapshot(s, view.get_width(), view.get_height()), s.to_node())[1])(Gtk.Snapshot())
    live = pixels(win.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, view.get_width(), view.get_height())))
    cover = Gtk.Window(); cover.set_default_size(1920, 1080); cover.present(); cover.maximize(); pump(1)
    mirror.present(); pump(1)
    check("covered: mirror shows rendered frames", view.frames_stalled() and isinstance(mirror.picture.get_paintable(), Gdk.Texture))
    shown = mirror.picture.get_paintable()
    if isinstance(shown, Gdk.Texture):
        d = pixels(shown)
        if d[:2] == live[:2]:
            diff = sample_diff(live, d)
            check("paused frame matches the live view (right way up)", diff <= 6, f"max diff {diff}")
        else:
            check("paused frame matches the live view (right way up)", False, f"sizes {d[:2]} vs {live[:2]}")
    cover.close(); pump(1)
    check("uncovered: mirror back on the live view", isinstance(mirror.picture.get_paintable(), Gtk.WidgetPaintable))
    check("…detached buffers freed", view.detached_stage is None and not view.detached_free)
    win.lookup_action("pause").change_state(GLib.Variant("b", False)); pump(1)
    rate = fps(2)
    check("…and the main view renders itself again", rate > 50, f"{rate:.1f} fps")

    # Minimized (last: headless can't bring it back)
    win.minimize(); pump(0.6)
    check("minimized: stall seen within 0.6 s", view.frames_stalled())
    check("minimized: mirror shows rendered frames", isinstance(mirror.picture.get_paintable(), Gdk.Texture), type(mirror.picture.get_paintable()).__name__)
    serial = view.detached_serial
    rate = fps(3)
    check("minimized: mirror keeps getting new frames", rate > 40 and view.detached_serial - serial > 100, f"{rate:.1f} fps, {view.detached_serial - serial} frames")
    tex = mirror.picture.get_paintable()
    check("…at the main view's size", (tex.get_width(), tex.get_height()) == (view.get_width() * view.get_scale_factor(), view.get_height() * view.get_scale_factor()),
          f"{tex.get_width()}x{tex.get_height()}")
    check("buffers and fences are reused/deleted, not piling up", view.detached_in_use + len(view.detached_free) <= 4
          and len(view.detached_out) <= 4 and len(view.detached_done_fences) <= 4,
          f"in_use {view.detached_in_use} out {len(view.detached_out)} free {len(view.detached_free)} fences {len(view.detached_done_fences)}")

    mirror.close(); pump(0.5)
    rate = fps(2)
    check("mirror closed: nothing renders while hidden", rate < 1, f"{rate:.1f} fps")
GLib.timeout_add(4000, lambda: (go(), False)[1])
app.run([])
