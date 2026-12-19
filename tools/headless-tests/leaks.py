# Memory-leak audit: exercises the real open/close/render/dialog/menu
# paths and reports RSS growth and object survivors per phase.
# Growth is reported as first-half vs second-half slope: linear growth
# across rounds means a leak; growth that flattens means caches.
import gi, os, sys, gc, math, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Gdk, Adw
import cairo
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
# These checks draw through the Cairo code path (GL is the default).
if not os.environ.get("MELANGE_MINI_RENDERER"):
    os.environ["MELANGE_MINI_RENDERER"] = "cairo"
from melange.main import MelangeApplication
from melange import aux_window as A
from melange.window import MAX_PENDING_AUDIO_BYTES
from melange.mini_visualizer_base import PALETTE_STOPS, _PALETTE_LUTS, update_main_visualizer_palette

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []
def check(label, ok, detail=""):
    ok = bool(ok); results.append(ok)
    print(("PASS " if ok else "FAIL ") + label + (f" {detail}" if detail else ""), flush=True)

def pump(n=10):
    for _ in range(n): GLib.MainContext.default().iteration(False)

def settle():
    gc.collect(); gc.collect(); pump(20); gc.collect()

def rss_kb():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])

def survivors(t):
    return sum(1 for o in gc.get_objects() if isinstance(o, t))

def slope(samples):
    n = len(samples)
    if n < 4: return 0.0
    half = n // 2
    a = sum(samples[:half]) / half
    b = sum(samples[half:]) / (n - half)
    return b - a

def report_growth(name, samples):
    growth = samples[-1] - samples[0]
    sl = slope(samples)
    print(f"  [{name}] rss {samples[0]} -> {samples[-1]} kB ({growth:+d}); "
          f"slope first/second half: {sl:+.0f} kB", flush=True)
    return growth, sl

def sig(n=2048):
    return [math.sin(i * 0.05) * (1.0 if i % 500 < 250 else -0.7) for i in range(n)]

def feed(aw, l, r, mono, n=1):
    for _ in range(n):
        aw.push_audio(l, r, None, mono)

def draw(aw, w, h, prep=True):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    if prep:
        aw.last_spectrogram_frame_time = 0.0
        aw.last_waterfall_frame_time = 0.0
        aw.last_pipes_band_frame_time = 0.0
    aw.on_draw(aw.drawing_area, cr, w, h)

def phase(name, fn):
    try:
        settle(); before = rss_kb()
        fn()
        settle(); after = rss_kb()
        print(f"  [{name}] phase rss {before} -> {after} kB ({after - before:+d})", flush=True)
    except Exception:
        print(f"EXCEPTION in phase {name}:", flush=True)
        print(traceback.format_exc(), flush=True)
        results.append(False)

def run(win):
    if win.projectm_view is None or not win.projectm_view.size_known:
        return True
    l = sig(); r = [x * -0.9 for x in l]
    mono = [(a + b) / 2.0 for a, b in zip(l, r)]
    KINDS = list(A.AUX_WINDOW_TITLES)

    # ── A: open/close churn through the real toggle path ──────────
    def churn():
        samples = []
        for rnd in range(12):
            for kind in KINDS:
                aw = A.AuxVisualizerWindow(win, kind)
                win.aux_windows[kind] = aw
                win.apply_mini_viz_background_overrides(aw)
                aw.present(); pump(5)
                feed(aw, l, r, mono, 2); draw(aw, 360, 220)
                del aw
                popped = win.aux_windows.pop(kind, None)
                if popped is not None: popped.close()
                del popped
            pump(20); settle(); samples.append(rss_kb())
        growth, sl = report_growth("A open/close x12 rounds", samples)
        n = survivors(A.AuxVisualizerWindow)
        check("A: no AuxVisualizerWindow survives close+gc", n == 0, f"{n} survivors")
        # 0 survivors + a small bounded total (allocator retention,
        # not a per-window leak): 132 churned windows historically
        # cost 2-3 MB total, noise included.
        check("A: rss growth bounded (allocator noise, not a leak)", growth <= 8192,
              f"{growth:+d} kB total, slope {sl:+.0f} kB/round")
    phase("A open/close churn", churn)

    # ── B: sustained heavy drawing of the perf-hot paths ──────────
    def heavy():
        aw = A.AuxVisualizerWindow(win, "oscilloscope")
        aw.present(); pump(5)
        aw.color_style = "gradient"; aw.line_gradient = "rainbow"
        aw.scope_time_base = 2048; aw.scope_curved = True
        feed(aw, l, r, mono, 4)
        s0 = rss_kb()
        for _ in range(800): draw(aw, 360, 220, prep=False)
        settle(); print(f"  [B oscilloscope rainbow 800 frames] {rss_kb() - s0:+d} kB", flush=True)
        aw.close()
        for kind in ("waterfall", "spectrogram", "spectrum"):
            aw = A.AuxVisualizerWindow(win, kind)
            aw.present(); pump(5)
            aw.color_sync = 1.0
            if hasattr(aw, f"{kind}_palette"): setattr(aw, f"{kind}_palette", "main")
            feed(aw, l, r, mono, 4)
            keys_before = set(_PALETTE_LUTS)
            s0 = rss_kb()
            for i in range(600):
                if i % 15 == 0:
                    update_main_visualizer_palette(bytes(((i * 7) % 255, (i * 13) % 255, (i * 29) % 255, 255) * 1024))
                draw(aw, 520, 360)
            settle()
            print(f"  [B {kind} matched 600 frames] {rss_kb() - s0:+d} kB", flush=True)
            # after close: the window's own effective-palette entries
            # must be gone; "main" itself may be present or absent
            # depending on where the last update/pop cycle left it.
            aw.close(); del aw; settle()
            leaked = {k for k in set(_PALETTE_LUTS) - keys_before if k != "main"}
            check(f"B: {kind} palette LUT cleaned up after close", not leaked,
                  f"left: {sorted(leaked)[:3]}" if leaked else "")
    phase("B heavy draw loops", heavy)

    # ── C: settings-dialog churn on a presented window ────────────
    def dialogs():
        aw = A.AuxVisualizerWindow(win, "vu")
        aw.present(); pump(20)
        feed(aw, l, r, mono, 2)
        samples = []
        for i in range(20):
            aw.on_settings_button_clicked(None); pump(20)
            if aw.settings_dialog is not None:
                aw.settings_dialog.close(); pump(20)
            settle(); samples.append(rss_kb())
        report_growth("C settings dialog x20", samples)
        aw.close(); del aw; settle()
        n = survivors(Adw.Dialog)
        check("C: no Adw.Dialog survives", n == 0, f"{n} survivors")
        if n:
            d = next(o for o in gc.get_objects() if isinstance(o, Adw.Dialog))
            refs = [type(x).__name__ for x in gc.get_referrers(d)][:6]
            print(f"  [C] sample dialog referrers: {refs}", flush=True)
    phase("C settings dialog churn", dialogs)

    # ── D: main-window right-click popover churn ─────────────────
    def menus():
        samples = []
        for i in range(60):
            win.on_content_right_click(None, 1, 100 + i, 100 + i); pump(8)
            if i % 10 == 9:
                settle(); samples.append(rss_kb())
        growth, sl = report_growth("D content menu x60", samples)
        n = survivors(Gtk.PopoverMenu)
        check("D: no PopoverMenu survives", n == 0, f"{n} survivors")
        # The headless compositor can't take pointer grabs for
        # popups (the Gdk-WARNING flood this phase prints), so RSS
        # growth here is inflated by GTK's failed-popup state and
        # does not reflect the real desktop - reported, not gated.
        print(f"  [D] rss growth {growth:+d} kB (headless popup-grab "
              f"failures inflate this; not gated)", flush=True)
    phase("D content menu churn", menus)

    # ── E: the real audio forward path, sustained ────────────────
    def forward():
        aw = A.AuxVisualizerWindow(win, "spectrum")
        win.aux_windows["spectrum"] = aw; aw.present(); pump(5)
        feed(aw, l, r, mono, 4)
        import array as _array
        chunk = _array.array("h", [int(20000 * math.sin(i * 0.1)) for i in range(2048)] * 2).tobytes()
        samples = []
        for i in range(1200):
            win.forward_audio_to_aux_windows(chunk)
            if i % 200 == 199:
                settle(); samples.append(rss_kb())
        growth, sl = report_growth("E forward_audio x1200", samples)
        check("E: pending audio bounded", len(win.pending_audio) <= MAX_PENDING_AUDIO_BYTES,
              f"{len(win.pending_audio)} B pending (cap {MAX_PENDING_AUDIO_BYTES})")
        check("E: rss growth flattens", sl <= 512, f"slope {sl:+.0f} kB, total {growth:+d} kB")
        win.aux_windows.pop("spectrum", None); aw.close()
    phase("E audio forward", forward)

    print(f"SUMMARY {sum(results)}/{len(results)} passed", flush=True)
    os._exit(0 if all(results) else 1)

app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
