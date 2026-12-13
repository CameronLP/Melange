# Startup / steady-state memory probe. Not PASS/FAIL - prints RSS at
# each stage, the tracemalloc top 15 after the main window settles,
# and the PresetTreeNode count (the preset browser's tree nodes).
# Run like the other headless scripts (see README.md). Absolute RSS
# under headless mutter uses software GL; compare runs, not machines.
import gi, os, gc, time, tracemalloc, sys
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"

def rss():
    d = {}
    for line in open("/proc/self/status"):
        k, _, v = line.partition(":")
        if k in ("VmRSS", "RssAnon", "RssFile"):
            d[k] = int(v.split()[0]) // 1024
    return d

print("START", rss(), flush=True)
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
tracemalloc.start(8)
from melange.main import MelangeApplication
from melange import window as W
print("IMPORTED", rss(), flush=True)
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
state = {}

def pump(sec):
    end = time.monotonic() + sec
    ctx = GLib.MainContext.default()
    while time.monotonic() < end:
        ctx.iteration(False); time.sleep(0.002)

def go():
    win = app.props.active_window
    pump(6)
    gc.collect()
    print("WINDOW", rss(), flush=True)
    print("PresetTreeNode", sum(1 for o in gc.get_objects() if isinstance(o, W.PresetTreeNode)), flush=True)
    print("py objects", len(gc.get_objects()), flush=True)
    snap = tracemalloc.take_snapshot()
    print("tracemalloc total MB", round(sum(s.size for s in snap.statistics("filename")) / 1e6, 1))
    for s in snap.statistics("lineno")[:15]:
        print("  ", round(s.size / 1e6, 2), "MB", s.traceback[0])
    print("top allocation sites with callers:")
    for s in snap.statistics("traceback")[:6]:
        print("  ", round(s.size / 1e6, 2), "MB")
        for frame in s.traceback.format(limit=6):
            print("     ", frame.strip())
    from melange.aux_window import AuxVisualizerWindow
    kinds = ["spectrum", "waterfall", "terrain", "oscilloscope", "spectrogram", "vu"]
    for k in kinds:
        a = AuxVisualizerWindow(win, k); a.present()
    pump(8)
    gc.collect()
    print("WITH 6 AUX", rss(), flush=True)
    app.quit()
    return False

GLib.timeout_add(500, go)
app.run([])
print("SUMMARY done", flush=True)
os._exit(0)
