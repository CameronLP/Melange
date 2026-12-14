# Checks for the app-efficiency fixes (docs/app-efficiency-plan.md):
# Framerate default, color sampling only while something uses the main
# visualizer's colors, the pause snapshot freed on unpause, and the
# audio-device refresh running its pactl query off the main thread, and
# the `pactl subscribe` child dying with Melange even on SIGKILL.
# Run like the other headless scripts (see README.md).
import gi, os, time, threading
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/config"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange.main import MelangeApplication
from melange.aux_window import AuxVisualizerWindow

app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
results = []

def check(label, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + label + (f" {detail}" if detail else ""), flush=True)

def pump(sec):
    end = time.monotonic() + sec
    ctx = GLib.MainContext.default()
    while time.monotonic() < end:
        ctx.iteration(False); time.sleep(0.002)

def go():
    try:
        run()
    except Exception:
        import traceback; traceback.print_exc()
        results.append(False)
    print(f"SUMMARY {sum(results)}/{len(results)} passed", flush=True)
    os._exit(0)

def run():
    win = app.props.active_window
    view = win.projectm_view
    pump(3)

    # Framerate default
    check("framerate slider defaults to 60", win.framerate_scale.get_value() == 60.0,
          win.framerate_scale.get_value())
    check("projectM view frame cap defaults to 60", view.frame_rate_cap == 60, view.frame_rate_cap)

    # Color sampling gate
    calls = [0]
    original = view.sample_colors
    def counting(*a):
        calls[0] += 1
        return original(*a)
    view.sample_colors = counting

    renders = [0]
    original_render = view.render_projectm_into
    def counting_render(fb):
        renders[0] += 1
        return original_render(fb)
    view.render_projectm_into = counting_render
    pump(2)
    check("main view renders headless", renders[0] > 10, renders[0])
    check("no aux windows: colors not wanted", not win.main_colors_wanted())
    check("no aux windows: no color readback", calls[0] == 0, calls[0])

    aux = AuxVisualizerWindow(win, "spectrum")
    win.aux_windows["spectrum"] = aux
    aux.present()
    calls[0] = 0
    pump(2)
    check("default spectrum doesn't use main colors", not aux.uses_main_colors())
    check("default spectrum open: no color readback", calls[0] == 0, calls[0])

    aux.color_sync = 1.0
    calls[0] = 0
    pump(2)
    check("Match on: colors wanted", win.main_colors_wanted())
    check("Match on: readback runs", calls[0] >= 5, calls[0])

    aux.color_sync = 0.0
    aux.background_mode = "main"
    check("Main Visualizer background: colors wanted", aux.uses_main_colors())
    aux.background_mode = "system"

    check("off again: colors not wanted", not win.main_colors_wanted())
    win.now_playing_text_source = "main"
    check("Now Playing following main: colors wanted", win.main_colors_wanted())
    win.now_playing_text_source = "custom"

    # Pause snapshot freed on unpause
    view.set_paused(True)
    pump(0.5)
    check("paused: frame kept", view.frozen is not None)
    view.set_paused(False)
    pump(0.5)
    check("unpaused: kept frame freed", view.frozen is None)

    # Audio device refresh: pactl off the main thread, result applied
    threads = []
    original_query = win.query_sinks_for_event
    def recording(generation):
        threads.append(threading.current_thread() is not threading.main_thread())
        return original_query(generation)
    win.query_sinks_for_event = recording
    win.audio_source_choices = []
    win.run_pactl_event()
    pump(3)
    check("pactl query ran on a worker thread", threads == [True], threads)
    check("audio source list rebuilt", len(win.audio_source_choices) >= 2,
          [v for v, _ in win.audio_source_choices])

    # Preset browser tree: folders only until expanded
    import gc
    from melange.window import PresetTreeNode
    gc.collect()
    nodes = sum(1 for o in gc.get_objects() if isinstance(o, PresetTreeNode))
    check("preset tree builds only top-level nodes up front", nodes < 200, nodes)
    root = win.preset_tree_root
    check("preset tree has top-level folders", root.get_n_items() > 0, root.get_n_items())
    folder = root.get_item(root.get_n_items() - 1)
    children = win.preset_tree_children(folder.level)
    check("expanding a folder yields its contents", len(children) > 0 and folder.title.endswith(")"),
          f"{folder.title}: {len(children)}")
    leaf = children[-1]
    while leaf.preset_name is None:
        leaf = win.preset_tree_children(leaf.level)[-1]
    check("tree leaves are real catalog presets", win.presets.contains(leaf.preset_name), leaf.preset_name)

    # A stale generation is dropped
    before = list(win.audio_source_choices)
    win.on_pactl_event([("bogus", "Bogus")], win.pactl_event_generation - 1)
    check("stale pactl result ignored", win.audio_source_choices == before)

    # pactl subscribe must not outlive a killed Melange: spawn it the way
    # watch_audio_changes does (from a thread, with _die_with_parent) in a
    # helper process, SIGKILL the helper, and the pactl child must go too.
    import signal, subprocess, sys
    helper = subprocess.Popen([sys.executable, "-c", (
        "import subprocess, threading, time\n"
        "from gi.repository import Gio\n"
        "Gio.Resource.load('/app/share/melange/melange.gresource')._register()\n"
        "from melange.window import _die_with_parent\n"
        "def spawn():\n"
        "    p = subprocess.Popen(['pactl', 'subscribe'], stdout=subprocess.PIPE,"
        " text=True, preexec_fn=_die_with_parent)\n"
        "    print(p.pid, flush=True)\n"
        "    for _ in p.stdout: pass\n"
        "threading.Thread(target=spawn, daemon=True).start()\n"
        "time.sleep(60)\n")], stdout=subprocess.PIPE, text=True)
    pactl_pid = int(helper.stdout.readline())
    alive_before = os.path.exists(f"/proc/{pactl_pid}")
    os.kill(helper.pid, signal.SIGKILL); helper.wait()
    gone = False
    for _ in range(100):
        try:
            os.waitpid(pactl_pid, os.WNOHANG)  # reap if reparented to us
        except ChildProcessError:
            pass
        if not os.path.exists(f"/proc/{pactl_pid}"):
            gone = True; break
        time.sleep(0.02)
    if not gone:
        os.kill(pactl_pid, signal.SIGKILL)
    check("pactl subscribe dies when Melange is SIGKILLed", alive_before and gone,
          f"pid {pactl_pid} alive_before={alive_before} gone={gone}")
    check("app's own pactl subscribe child is running",
          getattr(win, "_pactl_process", None) is not None
          and win._pactl_process.poll() is None)

GLib.timeout_add(500, lambda: (go(), False)[1])
app.run([])
