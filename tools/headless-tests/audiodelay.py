# Output delay: the visuals wait for outputs that play late (Bluetooth).
# Reads a sink's latency from pw-dump output; holds captured audio back
# by it (plus Extra Delay) before any visualizer gets it; passes audio
# straight on when it's off; the two Preferences rows exist and are saved.
import gi, os, sys, json, time, traceback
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

# The shape of real pw-dump output (a Bluetooth sink, AAC, 2026-12-20).
DUMP = json.dumps([
    {"id": 30, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "Dummy-Driver"}, "params": {}}},
    {"id": 102, "type": "PipeWire:Interface:Node", "info": {
        "props": {"node.name": "bluez_output.AA_BB.1", "node.description": "Earbuds", "media.class": "Audio/Sink"},
        "params": {"Latency": [
            {"direction": "Input", "minQuantum": 0.0, "maxQuantum": 0.0, "minRate": 0, "maxRate": 0, "minNs": 194659863, "maxNs": 194659863},
            {"direction": "Output", "minNs": 5, "maxNs": 5}]}}},
    {"id": 104, "type": "PipeWire:Interface:Node", "info": {
        "props": {"node.name": "alsa_output.speakers", "node.description": "Speakers", "media.class": "Audio/Sink"},
        "params": {"Latency": []}}},
])

def run(win):
    ms, label = W.output_latency_from_dump(DUMP, "bluez_output.AA_BB.1")
    check("reads a Bluetooth sink's latency from pw-dump", abs(ms - 194.66) < 0.01 and label == "Earbuds: 195 ms", f"{ms:.2f} ms, {label!r}")
    ms, label = W.output_latency_from_dump(DUMP, "alsa_output.speakers")
    check("an output that reports none: no delay", ms == 0 and label == "Speakers: no delay", repr(label))
    check("an unknown output or unreadable dump: no delay",
          W.output_latency_from_dump(DUMP, "missing")[0] == 0 and W.output_latency_from_dump("not json", "x")[0] == 0)

    keys = [key for key, *_ in win.keyed_preference_controls()]
    check("Match Output Delay and Extra Delay are in Preferences (and saved)",
          any(k.endswith("/Match Output Delay") for k in keys) and any(k.endswith("/Extra Delay") for k in keys))
    check("Match Output Delay is on by default", win.audio_delay_match_row.get_active())

    arrivals = []
    real_queue = win.queue_audio
    def spy(data):
        arrivals.append((time.monotonic(), data)); real_queue(data)
    win.queue_audio = spy

    # Off: straight on, no waiting.
    win.audio_delay_match_row.set_active(False); win.audio_delay_extra_scale.set_value(0)
    win.set_output_latency(195.0, "Earbuds: 195 ms")
    t0 = time.monotonic(); win.receive_audio(b"\x01\x00\x01\x00" * 256)
    check("with it off, audio goes straight on", arrivals and arrivals[-1][0] - t0 < 0.005)

    # On: held back by the output's 195 ms.
    win.audio_delay_match_row.set_active(True)
    check("the row shows the output and its delay", "Earbuds: 195 ms" in win.audio_delay_match_row.get_subtitle())
    arrivals.clear()
    sent = time.monotonic()
    for k in range(5):
        GLib.timeout_add(20 * k, lambda k=k: (win.receive_audio(bytes([k]) * 4096), False)[1])
    def measure():
        waits = [t - (sent + 0.020 * k) for k, (t, _) in enumerate(arrivals)]
        check("audio is held back by the output's delay", len(waits) == 5 and all(0.190 <= w <= 0.230 for w in waits),
              "waits " + ", ".join(f"{w * 1000:.0f}" for w in waits) + " ms")
        check("and arrives in order, nothing lost", [d[0] for _, d in arrivals] == [0, 1, 2, 3, 4])
        # Extra Delay adds on.
        arrivals.clear(); win.audio_delay_extra_scale.set_value(100)
        t1 = time.monotonic(); win.receive_audio(b"\x02" * 4096)
        GLib.timeout_add(500, extra, t1); return False
    def extra(t1):
        wait = arrivals[0][0] - t1 if arrivals else -1
        check("Extra Delay adds to it", 0.290 <= wait <= 0.330, f"waited {wait * 1000:.0f} ms (195 + 100)")
        # A source change drops held-back audio.
        arrivals.clear(); win.receive_audio(b"\x03" * 4096); win.clear_delayed_audio()
        GLib.timeout_add(500, cleared); return False
    def cleared():
        check("changing the source drops audio still held back", not arrivals)
        win.audio_delay_extra_scale.set_value(0)
        print("errors", len(errors), errors[:1], flush=True)
        print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
    GLib.timeout_add(600, measure)
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2500, run, a.get_active_window()))
app.run([])
