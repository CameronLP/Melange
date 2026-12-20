# The eleven kinds added after the Fun group went: each reacts to the
# music it is given (known inputs -> known readings), renders with every
# style and Color Style, settles when the audio stops, and opens its
# settings. Run like the other headless scripts (see README.md).
import gi, os, math, time, random, traceback
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
import cairo
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
if not os.environ.get("MELANGE_MINI_RENDERER"):
    os.environ["MELANGE_MINI_RENDERER"] = "cairo"
from melange.main import MelangeApplication
from melange import aux_window as A
from melange.aux_common import NEW_AUX_KINDS, ANIMATED_AUX_KINDS, log_bands
from melange.kinds.chroma import NOTE_NAMES

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
RATE, CHUNK = 44100, 1024
fails = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        fails.append(label)


def pump(n=3):
    ctx = GLib.MainContext.default()
    for _ in range(n):
        ctx.iteration(False)


def chunks(fn, seconds, start=0.0):
    """Stereo chunks of fn(t) -> (left, right), `seconds` long."""
    total = int(seconds * RATE)
    for offset in range(0, total, CHUNK):
        left, right = [], []
        for i in range(offset, min(total, offset + CHUNK)):
            l, r = fn(start + i / RATE)
            left.append(l); right.append(r)
        yield left, right


def sine(f, amp=0.5, pan=0.0):
    tau = 2 * math.pi
    gl, gr = min(1.0, 1 - pan), min(1.0, 1 + pan)
    return lambda t: (amp * gl * math.sin(tau * f * t), amp * gr * math.sin(tau * f * t))


def mix(*fns):
    return lambda t: tuple(sum(v) for v in zip(*(f(t) for f in fns)))


rng = random.Random(3)
def music(t):
    """Kick + bass + chord + hats, like the screenshots' loop."""
    tau = 2 * math.pi
    beat, half = t % 0.5, (t + 0.25) % 0.5
    kick = math.exp(-beat * 9) * math.sin(tau * (50 * beat + 5 * (1 - math.exp(-beat * 30))))
    bass = 0.35 * math.sin(tau * 82 * t)
    chord = sum(math.sin(tau * f * t) / n for n, f in enumerate((220, 330, 554, 880), 1)) * 0.12
    hat = rng.uniform(-1, 1) * math.exp(-half * 25) * 0.3
    v = 0.5 * kick + bass + chord + hat
    return v * 0.7, (v + 0.05 * chord) * 0.7


def feed(aw, fn, seconds, frames=True, realtime=False):
    for left, right in chunks(fn, seconds):
        aw.push_audio(left, right)
        if frames:
            render(aw)
        if realtime:
            time.sleep(len(left) / RATE)


def render(aw, w=360, h=260):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    aw.on_draw(aw.drawing_area, cr, w, h)
    return surf


def pixels(surf):
    data = bytes(surf.get_data())
    return data


def differs(a, b):
    da, db = pixels(a), pixels(b)
    return sum(1 for i in range(0, len(da), 4) if da[i:i + 4] != db[i:i + 4])


def run(win):
    try:
        tests(win)
    except Exception:
        traceback.print_exc()
        fails.append("exception")
    print(f"SUMMARY {'all passed' if not fails else str(len(fails)) + ' failed: ' + ', '.join(fails)}", flush=True)
    os._exit(0)


def opened(win, kind):
    aw = A.AuxVisualizerWindow(win, kind)
    aw.background_mode = "black"
    aw.frame_rate_cap = 0
    aw.present(); pump(5)
    return aw


STYLE_VALUES = {
    "radial_style": ("bars", "line", "dots"), "chroma_style": ("keys", "bars", "wheel"),
    "loudness_style": ("mirrored", "filled", "line"), "rings_style": ("rings", "discs"),
    "tuner_style": ("needle", "strip"), "polar_style": ("line", "filled", "stereo"),
    "retro_face": ("cream", "black"), "retro_ballistics": ("vu", "fast"),
    "pianoroll_range": ("48-96", "36-84", "36-96"), "terrain_sun": (True, False),
    "terrain_filled": (True, False), "starfield_streaks": (True, False),
}


def settles(aw, active, seconds):
    """Frames with no audio for `seconds`; whether it then stops."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pump(); render(aw); time.sleep(1 / 30)
    return not active()


def live(aw, fn, seconds):
    for left, right in chunks(fn, seconds):
        aw.push_audio(left, right); time.sleep(len(left) / RATE); render(aw)


def tests(win):
    silence = lambda t: (0.0, 0.0)

    # --- every kind: silent vs music, every style and Color Style ---
    for kind in NEW_AUX_KINDS:
        aw = opened(win, kind)
        animated = kind in ANIMATED_AUX_KINDS
        feed(aw, silence, 0.3, frames=False)
        quiet = render(aw)
        feed(aw, music, 1.5, realtime=animated)
        loud = render(aw)
        changed = differs(quiet, loud)
        check(f"{kind}: the music changes the picture", changed > 200, f"{changed} px")

        styles = [a for a in STYLE_VALUES if a.startswith(kind + "_")]
        failures = []
        for color_style in ("solid", "classic", "gradient"):
            aw.color_style = color_style
            for match in (0.0, 1.0):
                aw.color_sync = match
                for attr in styles:
                    for value in STYLE_VALUES[attr]:
                        setattr(aw, attr, value)
                        try:
                            for size in ((360, 260), (120, 80), (40, 30), (900, 600)):
                                render(aw, *size)
                        except Exception as error:
                            failures.append(f"{color_style}/{attr}={value}: {error!r}")
                try:
                    render(aw); aw.show_labels = not aw.show_labels; render(aw)
                except Exception as error:
                    failures.append(f"{color_style}: {error!r}")
        check(f"{kind}: every style, Color Style, Match and size draws", not failures, "; ".join(failures[:2]))

        try:
            aw.open_settings_dialog(); pump(10)
            ok = bool(getattr(aw, "settings_rows", {}))
        except Exception as error:
            ok = False; print(error)
        check(f"{kind}: settings open", ok)
        aw.close(); pump(5)

    # --- Tuner: known notes ---
    aw = opened(win, "tuner")
    def note_for(fn):
        aw.tuner_reset()
        feed(aw, fn, 0.6, frames=False)
        for _ in range(6):
            render(aw)
        if aw.tuner_frequency is None:
            return None
        name, octave, cents = aw.note_of(aw.tuner_frequency)
        return name, octave, cents
    for f, want in ((440.0, ("A", 4)), (261.63, ("C", 4)), (110.0, ("A", 2)), (82.41, ("E", 2))):
        got = note_for(sine(f))
        check(f"tuner: a {f} Hz tone reads {want[0]}{want[1]}", got is not None and got[:2] == want and abs(got[2]) < 5,
              got and f"{got[0]}{got[1]} {got[2]:+.1f} cents")
    # A rich tone (strong 2nd/3rd harmonics) must not read an octave up.
    rich = mix(sine(196, 0.25), sine(392, 0.35), sine(588, 0.3))
    got = note_for(rich)
    check("tuner: a rich G3 (loud overtones) reads G3, not an overtone", got is not None and got[:2] == ("G", 3), got and f"{got[0]}{got[1]}")
    got = note_for(sine(445.0))
    check("tuner: 445 Hz is ~20 cents sharp of A4", got is not None and got[0] == "A" and 15 < got[2] < 25, got and f"{got[2]:+.1f}")
    aw.tuner_reset(); feed(aw, silence, 0.5, frames=False); render(aw)
    check("tuner: silence shows no note", aw.tuner_frequency is None)
    aw.close(); pump(5)

    # --- Chromagram: a C major chord ---
    aw = opened(win, "chroma")
    feed(aw, mix(sine(261.63, 0.3), sine(329.63, 0.3), sine(392.0, 0.3)), 0.6, frames=False)
    for _ in range(4):
        render(aw)
    top = sorted(range(12), key=lambda i: -aw.chroma_levels[i])[:3]
    check("chroma: a C major chord lights C, E and G", set(top) == {0, 4, 7}, " ".join(NOTE_NAMES[i] for i in top))
    aw.close(); pump(5)

    # --- Stereo Field: placement ---
    aw = opened(win, "stereo")
    aw.num_bars = 16
    def pan_at(fn, f):
        aw.stereo_reset()
        for _ in range(3):
            feed(aw, fn, 0.3)
        bands = log_bands(aw.freq_min, aw.freq_max, aw.num_bars)
        i = next(k for k, (lo, hi) in enumerate(bands) if lo <= f < hi)
        return aw.stereo_pans[i]
    left, centre, right = pan_at(sine(1000, 0.5, -1.0), 1000), pan_at(sine(1000, 0.5), 1000), pan_at(sine(1000, 0.5, 1.0), 1000)
    check("stereo: a hard-left tone sits left, centred in the middle, hard-right right",
          left < -0.8 and abs(centre) < 0.1 and right > 0.8, f"{left:+.2f} {centre:+.2f} {right:+.2f}")
    aw.close(); pump(5)

    # --- Loudness History / Dynamics Meter: known readings ---
    aw = opened(win, "loudness")
    feed(aw, sine(1000, 0.5), 3.0, frames=False)
    reading = aw.loudness_readings[-1][1]
    check("loudness: a -6 dBFS sine reads -9 dB (its power)", abs(reading - -9.03) < 0.5, f"{reading:.2f} dB")
    aw.close(); pump(5)

    aw = opened(win, "dynamics")
    feed(aw, sine(1000, 0.5), 1.0, frames=False)
    sine_ratio = aw.dynamics_ratio
    check("dynamics: a sine's peak-to-average is 3 dB", sine_ratio is not None and abs(sine_ratio - 3.01) < 0.3, f"{sine_ratio}")
    aw.dynamics_reset(); feed(aw, music, 2.0, frames=False)
    check("dynamics: punchy music reads more dynamic than a sine", aw.dynamics_ratio > sine_ratio + 3, f"{aw.dynamics_ratio:.1f} dB")
    aw.close(); pump(5)

    # --- Rings / Radial: the band that's playing is the one that moves ---
    aw = opened(win, "rings")
    feed(aw, sine(60, 0.6), 0.5)
    check("rings: a bass tone moves the inner ring, not the outer", aw.rings_levels[0] > 0.5 and aw.rings_levels[-1] < 0.1,
          " ".join(f"{v:.2f}" for v in aw.rings_levels))
    aw.close(); pump(5)
    aw = opened(win, "radial")
    feed(aw, sine(60, 0.6), 0.5)
    levels = aw.bar_levels
    check("radial: a bass tone raises the low bars only", max(levels[:8]) > 0.5 and max(levels[-12:]) < 0.1)
    aw.close(); pump(5)

    # --- Animated kinds: react, and settle when the audio stops ---
    aw = opened(win, "speaker")
    peak = 0.0
    for left, right in chunks(sine(55, 0.7), 0.4):
        aw.push_audio(left, right); time.sleep(len(left) / RATE); render(aw); peak = max(peak, aw.speaker_cone)
    check("speaker: a bass tone pushes the cone out", peak > 0.4, f"{peak:.2f}")
    treble_only = 0.0
    aw.speaker_reset(); aw.spectrum_buffer.clear()
    for left, right in chunks(sine(6000, 0.7), 0.3):
        aw.push_audio(left, right); time.sleep(len(left) / RATE); render(aw); treble_only = max(treble_only, aw.speaker_cone)
    check("speaker: treble alone leaves the cone still (it lights the tweeter)", treble_only < 0.05 and aw.speaker_treble > 0.4,
          f"cone {treble_only:.2f}, tweeter {aw.speaker_treble:.2f}")
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        pump(); render(aw); time.sleep(1 / 60)
    check("speaker: with no audio the cone settles and drawing stops", abs(aw.speaker_cone) < 0.01 and not aw.speaker_active())
    aw.close(); pump(5)

    aw = opened(win, "fountain")
    def spray(fn, seconds=1.2):
        aw.fountain_reset()
        highest = 0.0
        for left, right in chunks(fn, seconds):
            aw.push_audio(left, right); time.sleep(len(left) / RATE); render(aw)
            if aw.fountain_particles:
                highest = max(highest, 260 - min(p[1] for p in aw.fountain_particles))
        return len(aw.fountain_particles), highest
    quiet_n, quiet_h = spray(mix(sine(60, 0.08), sine(800, 0.15)))
    loud_n, loud_h = spray(mix(sine(60, 0.7), sine(800, 0.5)))
    check("fountain: louder bass throws it higher, louder mids make more", loud_h > quiet_h * 1.4 and loud_n > quiet_n,
          f"height {quiet_h:.0f} -> {loud_h:.0f} px, particles {quiet_n} -> {loud_n}")
    _, _ = spray(sine(60, 0.6), 0.5)
    sparks = sum(1 for p in aw.fountain_particles if p[10])
    _, _ = spray(mix(sine(60, 0.6), sine(8000, 0.5)), 0.5)
    sparks_treble = sum(1 for p in aw.fountain_particles if p[10])
    check("fountain: treble throws sparks", sparks_treble > sparks + 5, f"{sparks} -> {sparks_treble}")
    end = time.monotonic() + 3.0
    while time.monotonic() < end:
        pump(); render(aw); time.sleep(1 / 30)
    check("fountain: with no audio it empties and drawing stops", not aw.fountain_particles and not aw.fountain_active())
    aw.close(); pump(5)

    aw = opened(win, "tunnel")
    for left, right in chunks(sine(60, 0.7), 1.0):
        aw.push_audio(left, right); time.sleep(len(left) / RATE); render(aw)
    newest = aw.tunnel_slices[-1][1]
    check("tunnel: new rings carry the sound (bass bulges the top)", max(newest[:4]) > 0.5 and max(newest[-8:]) < 0.1,
          " ".join(f"{v:.1f}" for v in newest[:6]))
    end = time.monotonic() + 4.0
    while time.monotonic() < end:
        pump(); render(aw); time.sleep(1 / 30)
    check("tunnel: with no audio the loud rings fly out and drawing stops", not aw.tunnel_active())
    # Frame Rate sets the timer.
    aw.frame_rate_cap = 20; aw.frame_rate_changed()
    timer = aw.anim_timer
    check("animated kinds draw at the Frame Rate", aw.tick_interval_ms() == 50 and timer)
    aw.close(); pump(5)
    source = GLib.MainContext.default().find_source_by_id(timer)
    check("closing stops the animation timer", source is None or source.is_destroyed())

    # --- Piano Roll: a melody and a chord ---
    aw = opened(win, "pianoroll")
    def strongest_note():
        recent = [notes for t, notes in list(aw.pianoroll_columns)[-4:] if notes]
        if not recent:
            return None
        return max(recent[-1], key=recent[-1].get)
    melody = []
    for midi in (60, 64, 67, 72):
        f = 440 * 2 ** ((midi - 69) / 12)
        feed(aw, sine(f, 0.4), 0.4, frames=False)
        melody.append(strongest_note())
    check("piano roll: a melody C4 E4 G4 C5 is written in order", melody == [60, 64, 67, 72], str(melody))
    aw.pianoroll_reset()
    feed(aw, mix(sine(261.63, 0.25), sine(329.63, 0.25), sine(392.0, 0.25)), 0.5, frames=False)
    last = aw.pianoroll_columns[-1][1]
    check("piano roll: a C major chord shows C4, E4 and G4", {60, 64, 67} <= set(last), str(sorted(last)))
    render(aw)
    aw.close(); pump(5)

    # --- Retro Meters: the right needle moves ---
    aw = opened(win, "retro")
    live(aw, sine(70, 0.7), 0.8)
    bass_needles = list(aw.retro_needles)
    aw.retro_reset(); aw.spectrum_buffer.clear()
    live(aw, sine(8000, 0.7), 0.8)
    treble_needles = list(aw.retro_needles)
    check("retro: bass swings the BASS needle only, treble the TREBLE one",
          bass_needles[0] > 0.6 and bass_needles[2] < 0.1 and treble_needles[2] > 0.6 and treble_needles[0] < 0.1,
          f"bass {['%.2f' % n for n in bass_needles]}, treble {['%.2f' % n for n in treble_needles]}")
    check("retro: needles fall back to rest with no audio", settles(aw, aw.retro_active, 3.0))
    aw.close(); pump(5)

    # --- Starfield: louder is faster ---
    aw = opened(win, "starfield")
    live(aw, sine(800, 0.05), 1.0)
    slow = aw.starfield_cruise
    live(aw, mix(sine(60, 0.6), sine(800, 0.5)), 1.0)
    fast = aw.starfield_cruise
    check("starfield: louder music flies faster", fast > slow * 3, f"{slow:.2f} -> {fast:.2f}")
    check("starfield: stops with no audio", settles(aw, aw.starfield_active, 2.0))
    aw.close(); pump(5)

    # --- Audio Terrain / Spectral Bloom: the band playing is the one that rises ---
    aw = opened(win, "terrain")
    live(aw, sine(60, 0.7), 1.0)
    ridge = aw.terrain_ridges[-1][1]
    check("terrain: a bass tone raises the bass ridge (middle), not the treble", max(ridge[:3]) > 0.5 and max(ridge[-5:]) < 0.1)
    check("terrain: stops once the loud ridges have passed", settles(aw, aw.terrain_active, 5.0))
    aw.close(); pump(5)
    aw = opened(win, "bloom")
    live(aw, sine(60, 0.7), 0.6)
    check("bloom: a bass tone swells the bass blob, not the treble ones",
          aw.bloom_levels[0] > 0.5 and max(aw.bloom_levels[-3:]) < 0.1, " ".join(f"{v:.2f}" for v in aw.bloom_levels))
    check("bloom: stops with no audio", settles(aw, aw.bloom_active, 3.0))
    aw.close(); pump(5)

    # --- Polar Waveform: the ring swells with the loudness ---
    aw = opened(win, "polar")
    feed(aw, sine(220, 0.05), 0.5)
    quiet = aw.polar_level
    feed(aw, sine(220, 0.6), 0.5)
    check("polar: the ring swells with the loudness", aw.polar_level > quiet * 4, f"{quiet:.2f} -> {aw.polar_level:.2f}")
    aw.close(); pump(5)

    # Reset All empties each kind.
    aw = opened(win, "loudness")
    feed(aw, music, 0.5, frames=False)
    aw.reset_to_defaults(); pump(5)
    check("Reset All clears the history", not aw.loudness_readings)
    aw.close(); pump(5)


app.connect_after("activate", lambda a: GLib.timeout_add(300, run, a.get_active_window()))
app.run([])
