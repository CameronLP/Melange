# Boing Ball: animates on its own timer (moves, spins, bounces, turns at
# the walls), music raises the bounce and speeds the spin, the Style /
# Realistic Bounce / Squash on Impact options do what they say, a frame rate
# change keeps it animating, closing stops it.
import gi, os, sys, math, traceback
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
    check("in the Fun group of Preferences", any(label == "Boing Ball" for _, rows in W.MelangeWindow.VISUALIZER_ROWS for label, _ in rows))
    win.lookup_action(W.AUX_WINDOW_ACTIONS["boing"]).change_state(GLib.Variant("b", True))
    aw = win.aux_windows["boing"]
    check("opens as Boing Ball with its timer running", aw.get_title() == "Boing Ball" and aw.boing_timer)
    start = (aw.boing_x, aw.boing_angle, aw.boing_phase, aw.frames_drawn)
    def moved():
        check("moves, spins and bounces on its own", aw.boing_x != start[0] and aw.boing_angle != start[1] and aw.boing_phase != start[2], f"x {start[0]:.2f}->{aw.boing_x:.2f}")
        check("redraws as it moves", aw.frames_drawn - start[3] > 10, f"{aw.frames_drawn - start[3]} frames")
        # Walls: drive it into the right one.
        aw.boing_x, aw.boing_direction = 0.999, 1.0
        aw.boing_tick(); aw.boing_tick()
        check("turns around at a wall", aw.boing_direction == -1.0 and aw.boing_x < 1.0)
        # Music: same phase, quiet vs loud.
        w, h = aw.drawing_area.get_width(), aw.drawing_area.get_height()
        aw.boing_phase = 0.5
        aw.boing_level = 0.0; quiet = aw.boing_layout(w, h)[1]
        aw.boing_level = 1.0; loud = aw.boing_layout(w, h)[1]
        check("music raises the bounce", loud < quiet - 10, f"top of arc y {quiet:.0f} quiet, {loud:.0f} loud")
        aw.left = aw.right = [math.sin(i * 0.05) * 0.8 for i in range(1024)]
        a0 = aw.boing_angle; aw.boing_tick(); loud_spin = abs(aw.boing_angle - a0)
        aw.left = aw.right = [0.0] * 1024; aw.boing_level = 0.0
        a0 = aw.boing_angle; aw.boing_tick(); quiet_spin = abs(aw.boing_angle - a0)
        check("music spins it faster", loud_spin > quiet_spin * 1.5, f"{quiet_spin:.3f} -> {loud_spin:.3f} rad/tick")
        # Options default off: the original look and motion.
        check("options default to Classic, sine bounce, no squash", (aw.boing_style, aw.boing_gravity, aw.boing_squash) == ("classic", False, False))
        # Realistic Bounce: same top and floor, but a parabola: it
        # leaves and meets the floor faster (higher early in the arc).
        aw.boing_level = 0.0
        aw.boing_phase = 0.0; floor_cy = aw.boing_layout(w, h)[1]
        aw.boing_phase = 0.5; top_sine = aw.boing_layout(w, h)[1]
        aw.boing_phase = 0.15; early_sine = aw.boing_layout(w, h)[1]
        aw.boing_gravity = True
        aw.boing_phase = 0.5; top_grav = aw.boing_layout(w, h)[1]
        aw.boing_phase = 0.15; early_grav = aw.boing_layout(w, h)[1]
        check("Realistic Bounce: same peak, a gravity arc", abs(top_grav - top_sine) < 0.5 and early_grav < early_sine - 2,
              f"peak {top_sine:.0f}/{top_grav:.0f}, at 15% of the bounce y {early_sine:.0f} sine vs {early_grav:.0f} gravity (floor {floor_cy:.0f})")
        aw.boing_gravity = False
        # Squash: flat at the floor with the bottom on it, round in the air.
        aw.boing_squash = True
        aw.boing_phase = 0.0; cx, cy, r, floor_y, sx, sy = aw.boing_layout(w, h)
        bottom_round = floor_cy + r
        check("Squash on Impact: flatter and wider at the floor, bottom on the floor",
              sy < 0.9 and sx > 1.1 and abs((cy + r * sy) - bottom_round) < 0.5, f"x{sx:.2f} y{sy:.2f}")
        aw.boing_phase = 0.5; sx, sy = aw.boing_layout(w, h)[4:]
        check("Squash on Impact: round in mid-air", sx == sy == 1.0)
        aw.boing_squash = False
        # Smooth: draws, and differs from Classic.
        import cairo
        def render(style):
            aw.boing_style = style; aw.boing_phase = 0.4
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 240)
            aw.draw_boing(cairo.Context(surf), 300, 240); surf.flush()
            return bytes(surf.get_data())
        classic, smooth = render("classic"), render("smooth")
        diff = sum(1 for i in range(0, len(classic), 4) if classic[i:i + 3] != smooth[i:i + 3])
        check("Smooth style draws differently from Classic", diff > 2000, f"{diff} pixels differ")
        aw.boing_style = "classic"
        aw.frame_rate_cap = 15; aw.frame_rate_changed()
        x0 = aw.boing_x
        GLib.timeout_add(600, after_rate, x0); return False
    def after_rate(x0):
        check("a frame rate change keeps it animating", aw.boing_timer and aw.boing_x != x0)
        aw.close()
        GLib.timeout_add(500, closed); return False
    def closed():
        check("closing stops it", "boing" not in win.aux_windows)
        print("errors", len(errors), errors[:1], flush=True)
        print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
    GLib.timeout_add(1500, moved)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
