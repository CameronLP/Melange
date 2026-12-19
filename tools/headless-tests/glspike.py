# GPU mini visualizers, phase 1 (docs/mini-viz-gl-rewrite.md): for each
# Spectrum / Spectrogram setup, the same window drawn with Cairo and with
# GL - screenshots of both ($OUT_DIR/gl-<case>-{cairo,gl}.png), how far
# apart they are, and the CPU each costs (whole process and main thread,
# minus a no-mini-visualizer baseline). Run like the other headless
# scripts (see README.md); needs no audio (a synthesized loop is fed in).
import array, gi, math, os, random, time, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Graphene, Gtk
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
import cairo
from melange import window as W
from melange import mini_gl
from melange.aux_window import AuxVisualizerWindow
from melange.main import MelangeApplication

def no_capture(self, sink_name=None, microphone=False):
    self.current_sink = sink_name or ""
W.MelangeWindow.start_system_audio = no_capture
W.MelangeWindow.watch_audio_changes = lambda self, *a, **k: None

RATE, CHUNK = 44100, 1024
MEASURE_S = float(os.environ.get("MEASURE_S", "5"))

def make_loop():
    rng, out = random.Random(1), array.array("h")
    tau = 2 * math.pi
    for i in range(RATE * 2):
        t = i / RATE
        beat, half = t % 0.5, (t + 0.25) % 0.5
        kick = math.exp(-beat * 9) * math.sin(tau * (50 * beat + 5 * (1 - math.exp(-beat * 30))))
        bass = 0.35 * math.sin(tau * 82 * t) * (0.4 + 0.6 * min(1, beat * 4))
        chord = sum(math.sin(tau * f * t) / n for n, f in enumerate((220, 330, 554, 880, 1760), 1))
        hat = rng.uniform(-1, 1) * math.exp(-half * 25) * 0.35
        v = 0.55 * kick + bass + 0.14 * chord + hat
        s = int(max(-1, min(1, v * 0.75)) * 32767)
        out.extend((s, s))
    return out.tobytes()

LOOP = make_loop()
ctx = GLib.MainContext.default()
clock = {"start": None, "sent": 0}
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)

def pump(win, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if clock["start"] is None:
            clock["start"] = time.monotonic()
        due = int((time.monotonic() - clock["start"]) * RATE / CHUNK)
        if due - clock["sent"] > 8:
            clock["sent"] = due - 1
        while clock["sent"] < due:
            at = (clock["sent"] * CHUNK * 4) % (len(LOOP) - CHUNK * 4)
            win.pending_audio.extend(LOOP[at:at + CHUNK * 4])
            clock["sent"] += 1
            win.flush_pending_audio()
        ctx.iteration(False); time.sleep(0.001)

def main_thread_cpu():
    with open(f"/proc/self/task/{os.getpid()}/stat") as f:
        fields = f.read().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

def measure(win, seconds):
    p0, m0 = time.process_time(), main_thread_cpu()
    pump(win, seconds)
    return (time.process_time() - p0) / seconds * 100, (main_thread_cpu() - m0) / seconds * 100

def shot(window, name):
    window.unset_state_flags(Gtk.StateFlags.BACKDROP)
    w, h = window.get_width(), window.get_height()
    node = None
    for _ in range(20):
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(window).snapshot(snap, w, h)
        node = snap.to_node()
        if node: break
        pump(app.main_window, 0.1)
    texture = window.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w, h))
    texture.save_to_png(f"{OUT}/{name}.png")

def diff(a, b):
    """Mean absolute channel difference (0-255) and share of pixels off
    by more than 48 in any channel, over every 3rd pixel."""
    sa = cairo.ImageSurface.create_from_png(a); sb = cairo.ImageSurface.create_from_png(b)
    if (sa.get_width(), sa.get_height()) != (sb.get_width(), sb.get_height()):
        return None, None
    da, db = bytes(sa.get_data()), bytes(sb.get_data())
    total = off = n = 0
    for i in range(0, len(da) - 4, 12):
        d = [abs(da[i + c] - db[i + c]) for c in range(3)]
        total += sum(d); n += 3
        off += max(d) > 48
    return total / n, off / (n / 3) * 100

CASES = [
    ("bars", "spectrum", {}),
    ("bars-gradient-hold", "spectrum", {"color_style": "gradient", "line_gradient": "plasma",
                                        "spectrum_gradient_direction": "vertical", "peak_hold": True,
                                        "num_bars": 48}),
    ("led-classic-hold", "spectrum", {"spectrum_style": "led", "color_mode": "classic",
                                      "peak_hold": True, "peak_hold_style": "outline"}),
    ("smooth-mirror", "spectrum", {"spectrum_style": "smooth", "color_style": "gradient",
                                   "line_gradient": "ocean", "mirror_reflection": True,
                                   "peak_hold": True, "num_bars": 40}),
    ("spectrogram", "spectrogram", {"spectrogram_palette": "fire"}),
    ("spectrogram-vertical-mirror", "spectrogram", {"spectrogram_vertical": True,
                                                    "mirror_reflection": True,
                                                    "spectrogram_palette": "viridis"}),
    ("waterfall", "waterfall", {"waterfall_auto_rotate": False}),
    ("waterfall-flat-axes", "waterfall", {"waterfall_auto_rotate": False, "waterfall_height_scale": 0.0,
                                          "waterfall_show_axes": True, "waterfall_palette": "fire"}),
    ("waterfall-tall-rotate", "waterfall", {"waterfall_auto_rotate": True, "waterfall_height_scale": 1.5,
                                            "waterfall_textured": False, "waterfall_show_axes": True}),
    ("oscilloscope", "oscilloscope", {}),
    ("oscilloscope-gradient", "oscilloscope", {"color_style": "gradient", "line_gradient": "plasma",
                                               "scope_line_width": 2.5}),
    ("oscilloscope-amplitude-wide", "oscilloscope", {"color_style": "gradient", "line_gradient": "fire",
                                                     "scope_gradient_direction": "vertical",
                                                     "scope_line_width": 5.0, "scope_time_base": 2048,
                                                     "scope_trigger": False}),
    ("xy", "xy", {}),
    ("xy-straight-gradient", "xy", {"xy_curved": False, "color_style": "gradient", "line_gradient": "candy",
                                    "xy_line_width": 3.0}),
    ("xy-gonio-points", "xy", {"xy_goniometer": True, "xy_points": 256, "maintain_aspect_ratio": False,
                               "show_labels": True}),
    ("vectorscope", "vectorscope", {}),
    ("vectorscope-gradient-big-dots", "vectorscope", {"color_style": "gradient", "line_gradient": "fire",
                                                      "vector_dot_size": 3.0, "vector_persistence": 0.97}),
    ("vectorscope-transparent-fixed", "vectorscope", {"background_mode": "transparent",
                                                      "vector_auto_gain": False, "show_labels": False}),
]
# GLSPIKE_CASES=waterfall,bars runs only the cases whose names start with those.
if os.environ.get("GLSPIKE_CASES"):
    wanted = os.environ["GLSPIKE_CASES"].split(",")
    CASES = [c for c in CASES if any(c[0].startswith(w) for w in wanted)]

def open_case(win, kind, settings, renderer):
    mini_gl._renderer_choice = renderer
    aux = AuxVisualizerWindow(win, kind)
    aux.reset_to_defaults()
    for name, value in settings.items():
        setattr(aux, name, value)
    aux.settings_changed()
    win.aux_windows[kind] = aux
    aux.set_default_size(520, 360)
    aux.present()
    return aux

def close(win, aux):
    aux.close(); pump(win, 0.8)

def run():
    win = app.props.active_window
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    pump(win, 3)
    # projectM's own cost swings by tens of percent; measure without it.
    win.lookup_action("main-visualizer").change_state(GLib.Variant("b", False))
    pump(win, 2)
    base_total, base_main = measure(win, MEASURE_S)
    print(f"BASELINE total {base_total:.1f}% main {base_main:.1f}%", flush=True)

    rows = []
    for name, kind, settings in CASES:
        result = {"cairo": [], "gl": []}
        # cairo, gl, gl, cairo: drift in the machine's load cancels out.
        for round_index, renderer in enumerate(("cairo", "gl", "gl", "cairo")):
            aux = open_case(win, kind, settings, renderer)
            pump(win, {"spectrogram": 11, "waterfall": 4}.get(kind, 2))
            using_gl = aux.gl_canvas is not None
            if using_gl and not getattr(run, "renderer_logged", False):
                import ctypes
                aux.gl_canvas.make_current()
                mini_gl._gl.glGetString.restype = ctypes.c_char_p
                mini_gl._gl.glGetString.argtypes = [ctypes.c_uint]
                print("GL_RENDERER", mini_gl._gl.glGetString(0x1F01).decode(), flush=True)
                run.renderer_logged = True
            if renderer == "gl" and not using_gl:
                print(f"FAIL {name}: GL canvas fell back to Cairo", flush=True)
            if round_index < 2:
                shot(aux, f"gl-{name}-{renderer}")
            total, main = measure(win, MEASURE_S)
            result[renderer].append((total - base_total, main - base_main))
            close(win, aux)
        result = {r: tuple(sum(v[i] for v in vals) / len(vals) for i in range(2)) + (True,)
                  for r, vals in result.items()}
        mean, off = diff(f"{OUT}/gl-{name}-cairo.png", f"{OUT}/gl-{name}-gl.png")
        (ct, cm, _), (gt, gm, ok) = result["cairo"], result["gl"]
        print(f"CASE {name:30s} cairo total {ct:5.1f}% main {cm:5.1f}% | "
              f"gl total {gt:5.1f}% main {gm:5.1f}% | gl={ok} | diff mean {mean} off% {off}",
              flush=True)

def go():
    try:
        run()
    except Exception:
        traceback.print_exc()
    print("DONE", flush=True)
    os._exit(0)

GLib.timeout_add(500, lambda: (go(), False)[1])
app.run([])
