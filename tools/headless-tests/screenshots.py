# Takes the README / AppStream screenshots (docs/screenshots/). Run like
# the other headless scripts (see README.md); PNGs land in $OUT_DIR.
#
# Nothing of yours shows up in them: the config is isolated, the audio is
# a synthesized loop fed straight in (no capture), and Now Playing gets a
# made-up track instead of your media players.
#
# AUDITION=<file with one preset name per line> renders each of those to
# $OUT_DIR/audition-NN.png instead, for choosing presets.
import array, gi, math, os, random, time, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Graphene, Gtk
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
import cairo
from melange import window as W
from melange.aux_window import AuxVisualizerWindow
from melange.main import MelangeApplication

def no_capture(self, sink_name=None, microphone=False):
    self.current_sink = sink_name or ""

W.MelangeWindow.start_system_audio = no_capture
W.MelangeWindow.watch_audio_changes = lambda self, *a, **k: None
W.MelangeWindow.list_sink_labels = lambda self: [("", "Speakers"), ("headphones", "Headphones")]

class FakeWatcher:
    def __init__(self, *a): pass
    def set_preferred_source(self, name): pass
    def get_position_us(self, name): return 83_000_000
    def stop(self): pass

W.NowPlayingWatcher = FakeWatcher

RATE, CHUNK = 44100, 1024
MINI_GRID = (
    ("spectrum", "vu", "vectorscope"),
    ("oscilloscope", "spectrogram", "xy"),
    ("terrain", "waterfall", "pipes"),
)
MINI_WIDTHS, MINI_HEIGHT, GAP = (440, 440, 280), 280, 12

def make_loop():
    """Two seconds of 120 bpm kick, bass, a wide chord and hats (S16 stereo)."""
    rng, out = random.Random(1), array.array("h")
    tau = 2 * math.pi
    for i in range(RATE * 2):
        t = i / RATE
        beat, half = t % 0.5, (t + 0.25) % 0.5
        kick = math.exp(-beat * 9) * math.sin(tau * (50 * beat + 5 * (1 - math.exp(-beat * 30))))
        bass = 0.35 * math.sin(tau * 82 * t) * (0.4 + 0.6 * min(1, beat * 4))
        left = sum(math.sin(tau * f * t) / n for n, f in enumerate((220, 330, 554, 880, 1760), 1))
        right = sum(math.sin(tau * f * t + n) / n for n, f in enumerate((220.5, 277, 659, 990, 2217), 1))
        hat = rng.uniform(-1, 1) * math.exp(-half * 25) * 0.35
        air = rng.uniform(-1, 1) * 0.03
        for side, pan in ((left, 1.0), (right, 0.7)):
            v = 0.55 * kick + bass + 0.14 * side + hat * pan + air
            out.append(int(max(-1, min(1, v * 0.75)) * 32767))
    return out.tobytes()

LOOP = make_loop()
ctx = GLib.MainContext.default()
clock = {"start": None, "sent": 0}

def pump(win, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if clock["start"] is None:
            clock["start"] = time.monotonic()
        due = int((time.monotonic() - clock["start"]) * RATE / CHUNK)
        if due - clock["sent"] > 8:      # stalled: skip, don't burst
            clock["sent"] = due - 1
        while clock["sent"] < due:
            at = (clock["sent"] * CHUNK * 4) % (len(LOOP) - CHUNK * 4)
            win.pending_audio.extend(LOOP[at:at + CHUNK * 4])
            clock["sent"] += 1
            win.flush_pending_audio()
        ctx.iteration(False); time.sleep(0.001)

def shot(window, name):
    # Draw it as focused, whichever window the compositor gave focus.
    window.unset_state_flags(Gtk.StateFlags.BACKDROP)
    pump(app.main_window, 0.5)
    w, h = window.get_width(), window.get_height()
    for attempt in range(20):
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(window).snapshot(snap, w, h)
        node = snap.to_node()
        if node: break
        pump(app.main_window, 0.1)     # between layouts: nothing to draw yet
    texture = window.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w, h))
    texture.save_to_png(f"{OUT}/{name}.png")
    print("SHOT", name, w, h, flush=True)

def find(win, text):
    match = next((n for n in win.preset_paths if text in n), None)
    if match is None: print("NO PRESET", text, flush=True)
    return match

def audition(win):
    for i, line in enumerate(open(os.environ["AUDITION"]).read().splitlines()):
        name = find(win, line)
        if name:
            win.show_preset(name); pump(win, 5)
            shot(win, f"audition-{i:02d}")

def make_art():
    """Album art for the made-up track."""
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 400, 400)
    cr = cairo.Context(surface)
    sky = cairo.LinearGradient(0, 0, 0, 400)
    for at, rgb in ((0, (0.10, 0.07, 0.25)), (0.6, (0.85, 0.35, 0.35)), (1, (0.98, 0.78, 0.45))):
        sky.add_color_stop_rgb(at, *rgb)
    cr.set_source(sky); cr.paint()
    cr.set_source_rgb(1, 0.92, 0.75); cr.arc(200, 215, 70, 0, 2 * math.pi); cr.fill()
    for base, rgb in ((270, (0.45, 0.16, 0.30)), (320, (0.20, 0.07, 0.20))):
        cr.move_to(0, 400)
        for x in range(0, 401, 5):
            cr.line_to(x, base + 22 * math.sin(x / 60 + base))
        cr.line_to(400, 400); cr.set_source_rgb(*rgb); cr.fill()
    surface.write_to_png(f"{OUT}/art.png")
    return GLib.filename_to_uri(f"{OUT}/art.png", None)

def play(win, text, seconds=6):
    win.show_preset(find(win, text)); pump(win, seconds)

def expand(win, *titles):
    """Open these folders in the preset tree, outermost first, and scroll
    so the last one's presets show."""
    def list_view(widget):
        if isinstance(widget, Gtk.ListView): return widget
        child = widget.get_first_child()
        while child:
            found = list_view(child)
            if found: return found
            child = child.get_next_sibling()
    view = list_view(win.preset_page_stack.get_child_by_name("tree"))
    for title in titles:
        row = next(r for r in view.get_model() if r.get_item().title.startswith(title))
        row.set_expanded(True); pump(win, 0.3)
    view.scroll_to(row.get_position() + 7, Gtk.ListScrollFlags.NONE, None); pump(win, 0.3)

def scheme(win, value):
    Adw.StyleManager.get_default().set_color_scheme(value); pump(win, 1)

def minis(win):
    total_w = sum(MINI_WIDTHS) + GAP * 4
    total_h = MINI_HEIGHT * 3 + GAP * 4
    opened = {}
    for row in MINI_GRID:
        for kind, width in zip(row, MINI_WIDTHS):
            aux = AuxVisualizerWindow(win, kind)
            win.aux_windows[kind] = aux
            aux.set_default_size(width, MINI_HEIGHT); aux.present()
            opened[kind] = aux
    opened["spectrum"].color_style = "gradient"
    opened["spectrum"].line_gradient = "plasma"
    opened["terrain"].terrain_palette = "magma"
    opened["waterfall"].waterfall_palette = "viridis"
    opened["spectrogram"].spectrogram_palette = "fire"
    opened["xy"].color_style = "gradient"
    opened["xy"].line_gradient = "candy"
    opened["vu"].vu_style = "needle"
    opened["oscilloscope"].color_style = "gradient"
    opened["oscilloscope"].line_gradient = "ocean"
    pump(win, 30)      # long enough to fill the spectrogram
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, total_w, total_h)
    cr = cairo.Context(sheet)
    cr.set_source_rgb(0.12, 0.12, 0.13); cr.paint()
    y = GAP
    for row in MINI_GRID:
        x = GAP
        for kind, width in zip(row, MINI_WIDTHS):
            shot(opened[kind], f"mini-{kind}")
            image = cairo.ImageSurface.create_from_png(f"{OUT}/mini-{kind}.png")
            cr.set_source_surface(image, x + (width - image.get_width()) // 2,
                                  y + (MINI_HEIGHT - image.get_height()) // 2)
            cr.paint(); x += width + GAP
        y += MINI_HEIGHT + GAP
    sheet.write_to_png(f"{OUT}/mini-visualizers.png")
    for aux in opened.values(): aux.close()
    pump(win, 1)

def stage(win):
    scheme(win, Adw.ColorScheme.FORCE_DARK)
    play(win, "Flexi - alien web bouncer [39]")
    win.reveal_toolbar(); pump(win, 0.6); shot(win, "main")

    win.on_now_playing_changed({
        "title": "Desert Glass", "artist": "The Paper Comets", "album": "Long Way Down to Morning",
        "art_url": make_art(), "status": "Playing", "length_us": 245_000_000, "bus_name": "demo",
    })
    win.lookup_action("now-playing-enabled").change_state(GLib.Variant("b", True))
    play(win, "Geiss - Cauldron - painterly 2 (saturation remix)", 8)
    win.hide_toolbar(); pump(win, 0.6); shot(win, "now-playing")
    win.lookup_action("now-playing-enabled").change_state(GLib.Variant("b", False))

    win.show_sidebar_section("presets")
    expand(win, "Fractal", "Loops")
    play(win, "xtramartin (929)")
    win.reveal_toolbar(); pump(win, 0.6); shot(win, "presets")

    win.show_sidebar_section("settings")
    win.settings_stack.set_visible_child_name("visualizer")
    play(win, "Rovastar - Twilight Tunnel")
    win.reveal_toolbar(); pump(win, 0.6); shot(win, "preferences")

    scheme(win, Adw.ColorScheme.FORCE_LIGHT)
    for action in ("show-vu-meter", "show-xy-scope", "show-oscilloscope"):
        win.lookup_action(action).change_state(GLib.Variant("b", True))
    win.show_sidebar_section("visualizers")
    play(win, "Planet escher - sticks1")
    win.reveal_toolbar(); pump(win, 0.6); shot(win, "light")

    for aux in list(win.aux_windows.values()): aux.close()
    scheme(win, Adw.ColorScheme.FORCE_DARK)
    minis(win)
    aux = AuxVisualizerWindow(win, "spectrum"); win.aux_windows["spectrum"] = aux
    aux.set_default_size(720, 560); aux.present(); pump(win, 3)
    aux.open_settings_dialog(); pump(win, 3); shot(aux, "mini-settings")

def go(win):
    try:
        win.set_default_size(1280, 760)
        win.presets.set_cycle_interval(0)
        win.set_blend_time(0)
        pump(win, 2)
        audition(win) if os.environ.get("AUDITION") else stage(win)
    except Exception:
        traceback.print_exc()
    os._exit(0)

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
app.connect_after("activate", lambda a: GLib.timeout_add(300, lambda: go(a.main_window)))
app.run([])
