# Utah Teapot: turns on its own timer and redraws; music spins it faster
# and a beat makes the lid hop (and land); Lid Hops off keeps it shut;
# loud music makes steam, glow, wobble and a beat pulse, each of which
# can be turned off;
# standing still (no spin, no music) doesn't redraw; dragging rotates the
# view and Reset View restores it; each style draws; a frame rate change
# keeps it going; closing stops it.
import gi, os, sys, math, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange import window as W
from melange.mini_visualizer_base import VIEW_KINDS
W.MelangeWindow.start_system_audio = lambda self, *a, **k: setattr(self, "current_sink", "")
from melange.main import MelangeApplication
import cairo
errors = []; sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok); print(f"{'PASS' if ok else 'FAIL'} {label} {detail}", flush=True)
loud = [math.sin(i * 0.05) * 0.8 for i in range(1024)]
quiet = [0.0] * 1024
SR = 44100
def kick_chunks(count, bed=0.0, bpm=150, kicks=True):
    """1024-sample chunks: a 55 Hz kick drum every beat over a steady
    351 Hz tone of amplitude `bed` (the loud, compressed case)."""
    period = int(SR * 60 / bpm); out = []
    for c in range(count):
        chunk = []
        for i in range(c * 1024, (c + 1) * 1024):
            t = (i % period) / SR
            kick = 0.9 * math.exp(-t / 0.06) * math.sin(2 * math.pi * 55 * t) if kicks else 0.0
            chunk.append(max(-1.0, min(1.0, kick + bed * math.sin(i * 0.05))))
        out.append(chunk)
    return out
QUIET_KICKS = kick_chunks(60, bed=0.05)
LOUD_KICKS = kick_chunks(260, bed=0.6)
LOUD_TONE = kick_chunks(130, bed=0.6, kicks=False)
def run(win):
    check("in the Fun group of Preferences", any(label == "Utah Teapot" for _, rows in W.MelangeWindow.VISUALIZER_ROWS for label, _ in rows))
    check("is a view kind (drag, zoom, Reset View)", "teapot" in VIEW_KINDS)
    win.lookup_action(W.AUX_WINDOW_ACTIONS["teapot"]).change_state(GLib.Variant("b", True))
    aw = win.aux_windows["teapot"]
    check("opens as Utah Teapot with its timer running", aw.get_title() == "Utah Teapot" and aw.teapot_timer)
    start = (aw.teapot_spin, aw.frames_drawn)
    def turned():
        check("turns on its own and redraws", aw.teapot_spin != start[0] and aw.frames_drawn - start[1] > 10, f"{aw.frames_drawn - start[1]} frames")
        # Spin: quiet vs loud, one tick each.
        aw.left = aw.right = quiet; aw.teapot_level = 0.0
        s0 = aw.teapot_spin; aw.teapot_tick(); slow = (aw.teapot_spin - s0) % (2 * math.pi)
        aw.left = aw.right = loud
        s0 = aw.teapot_spin; aw.teapot_tick(); fast = (aw.teapot_spin - s0) % (2 * math.pi)
        check("music spins it faster", fast > slow * 1.5, f"{math.degrees(slow):.2f} -> {math.degrees(fast):.2f} deg/tick")
        # Beats come from the audio chunks (push_audio), as live.
        from melange.aux_common import BassOnsetDetector
        def feed(chunks):
            for chunk in chunks:
                aw.push_audio(chunk, chunk); aw.teapot_tick()
        def count_beats(chunks):
            detector = BassOnsetDetector()
            return sum(detector.push(c, c, aw.teapot_beat_sensitivity) for c in chunks)
        kicks = len(LOUD_KICKS) * 1024 / SR * 150 / 60
        hits = count_beats(LOUD_KICKS)
        check("a steady kick under loud music is heard (the old detector's blind spot)", hits >= 0.8 * kicks - 2, f"{hits} of {kicks:.0f} kicks")
        check("a loud tone with no kick is never a beat", count_beats(LOUD_TONE) == 0)
        def hop_peak():
            aw.teapot_beats = BassOnsetDetector(); aw.teapot_lid = aw.teapot_lid_velocity = 0.0
            peak = 0.0
            for chunk in QUIET_KICKS:
                aw.push_audio(chunk, chunk); aw.teapot_tick(); peak = max(peak, aw.teapot_lid)
            for _ in range(40):
                aw.push_audio(quiet, quiet); aw.teapot_tick()
            return peak, aw.teapot_lid
        peak, end = hop_peak()
        check("a beat makes the lid hop, and it lands", peak > 0.3 and end == 0.0, f"peak {peak:.2f}, after {end:.2f}")
        aw.teapot_lid_hop = False
        peak, _ = hop_peak()
        check("Lid Hops on the Beat off: the lid stays shut", peak == 0.0)
        aw.teapot_lid_hop = True
        # Reactions: a loud stretch with beats, then each one off.
        def loud_stretch():
            aw.teapot_beats = BassOnsetDetector()
            aw.teapot_heat = aw.teapot_wobble_amount = aw.teapot_pulse_level = 0.0; aw.teapot_puffs.clear()
            pulse = 0.0
            for chunk in LOUD_KICKS[:180]:
                aw.push_audio(chunk, chunk); aw.teapot_tick(); pulse = max(pulse, aw.teapot_pulse_level)
            return dict(heat=aw.teapot_heat, puffs=len(aw.teapot_puffs), wobble=aw.teapot_wobble_amount, pulse=pulse)
        on = loud_stretch()
        check("loud music: steam puffs from the spout", on["puffs"] > 5, f"{on['puffs']} puffs")
        check("loud music: it heats up (glow)", on["heat"] > 0.5, f"heat {on['heat']:.2f}")
        check("loud music: it wobbles", on["wobble"] > 0.3, f"wobble {on['wobble']:.2f}")
        check("a beat makes it pulse", on["pulse"] > 0.5, f"pulse {on['pulse']:.2f}")
        aw.teapot_style = "flat"
        def body_rgb():
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 240)
            aw.draw_with_colors(aw.drawing_area, cairo.Context(surf), 300, 240); surf.flush()
            data = surf.get_data(); i = (130 * 300 + 150) * 4
            return data[i + 2], data[i + 1], data[i]
        hot = body_rgb()
        check("glowing: drawn hotter (redder) than its own color", hot[0] > hot[2] + 60, f"body RGB {hot}")
        aw.teapot_steam = aw.teapot_glow = aw.teapot_wobble = aw.teapot_pulse = False
        off = loud_stretch()
        cold = body_rgb()
        check("each reaction off: no steam, glow, wobble or pulse",
              off["puffs"] == 0 and off["wobble"] == 0 and off["pulse"] == 0 and abs(cold[0] - cold[2]) < 40, f"{off}, body RGB {cold}")
        aw.teapot_steam = aw.teapot_glow = aw.teapot_wobble = aw.teapot_pulse = True
        aw.teapot_style = "smooth"
        # Standing still: no spin, no music -> no redraws, once it has
        # cooled down and the steam has gone.
        aw.teapot_spin_speed = 0; aw.left = aw.right = quiet; aw.teapot_level = 0.0
        aw.teapot_heat = aw.teapot_wobble_amount = aw.teapot_pulse_level = 0.0; aw.teapot_puffs.clear()
        GLib.timeout_add(200, idle_start); return False
    def idle_start():
        frames = aw.frames_drawn
        GLib.timeout_add(600, idle_end, frames); return False
    def idle_end(frames):
        check("standing still doesn't redraw", aw.frames_drawn - frames <= 1, f"{aw.frames_drawn - frames} frames in 0.6 s")
        # Match Main Visualizer: still standing still, the main color
        # changes -> it redraws in the blended color; its own color is kept.
        from melange import mini_visualizer_base as B
        aw.color_sync = 1.0; aw.teapot_style = "flat"
        B.MAIN_DOMINANT[0] = (1.0, 0.2, 0.1); B.MAIN_PALETTE_VERSION[0] += 1
        frames = aw.frames_drawn
        GLib.timeout_add(300, matched, frames); return False
    def matched(frames):
        from melange.kind_settings import KIND_REGISTRY
        check("Match Main Visualizer: redraws when the main color changes, even standing still", aw.frames_drawn > frames, f"{aw.frames_drawn - frames} frames")
        own = (aw.teapot_color.red, aw.teapot_color.green, aw.teapot_color.blue)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 240)
        aw.draw_with_colors(aw.drawing_area, cairo.Context(surf), 300, 240); surf.flush()
        data = surf.get_data(); i = (130 * 300 + 150) * 4; b, g, r = data[i], data[i + 1], data[i + 2]  # body, BGRA
        check("Match Main Visualizer: drawn in the main color, own color kept",
              r > b + 40 and own == (aw.teapot_color.red, aw.teapot_color.green, aw.teapot_color.blue), f"body RGB {r},{g},{b}")
        attrs = [s.attr for group in KIND_REGISTRY["teapot"]() for s in group.all_settings()]
        check("Match Main Visualizer row in its settings", "color_sync" in attrs)
        aw.color_sync = 0.0; aw.teapot_style = "smooth"
        aw.teapot_spin_speed = 25.0
        # Drag: rotate, then Reset View.
        az, el = aw.teapot_azimuth, aw.teapot_elevation
        aw.on_teapot_drag_begin(None, 0, 0); aw.on_teapot_drag_update(None, 100, 60); aw.on_view_drag_end()
        check("dragging rotates the view", aw.teapot_azimuth < az and aw.teapot_elevation < el,
              f"az {math.degrees(az):.0f} -> {math.degrees(aw.teapot_azimuth):.0f}, el {math.degrees(el):.0f} -> {math.degrees(aw.teapot_elevation):.0f}")
        aw.reset_view()
        check("Reset View restores the default angle", abs(aw.teapot_azimuth - az) < 1e-9 and abs(aw.teapot_elevation - el) < 1e-9)
        # Styles: each draws something, and differently.
        images = {}
        for style in ("smooth", "flat", "wireframe"):
            aw.teapot_style = style
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 240)
            aw.draw_teapot(cairo.Context(surf), 300, 240); surf.flush()
            images[style] = bytes(surf.get_data())
        bg = images["smooth"][:4]
        lit = {k: sum(1 for i in range(0, len(v), 4) if v[i:i + 4] != bg) for k, v in images.items()}
        differ = images["smooth"] != images["flat"] != images["wireframe"]
        check("Smooth, Flat and Wireframe all draw, differently", all(n > 2000 for n in lit.values()) and differ, str(lit))
        aw.teapot_style = "smooth"
        aw.frame_rate_cap = 15; aw.frame_rate_changed()
        s0 = aw.teapot_spin
        GLib.timeout_add(600, after_rate, s0); return False
    def after_rate(s0):
        check("a frame rate change keeps it turning", aw.teapot_timer and aw.teapot_spin != s0)
        aw.close()
        GLib.timeout_add(500, closed); return False
    def closed():
        check("closing stops it", "teapot" not in win.aux_windows)
        print("errors", len(errors), errors[:1], flush=True)
        print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
    GLib.timeout_add(1500, turned)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
