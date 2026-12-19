# Silence gate: mini visualizers hold their last frame after 3 s of digital
# silence, resume on sound, and keep drawing with the switch on (saved).
import gi, os, sys, time, math, array, traceback, collections
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib
OUT = os.environ["OUT_DIR"]
GLib.get_user_config_dir = lambda: f"{OUT}/silcfg"
Gio.Resource.load("/app/share/melange/melange.gresource")._register()
from melange import window as W
W.MelangeWindow.start_system_audio = lambda self, *a, **k: setattr(self, "current_sink", "")
from melange.main import MelangeApplication
from melange import aux_window as A
errors=[]; sys.excepthook=lambda t,v,tb: errors.append("".join(traceback.format_exception(t,v,tb)))
draws=collections.Counter()
# Counts audio reaching each window (each push is a frame, GL or Cairo).
op=A.AuxVisualizerWindow.push_audio
def push_audio(self,*a,**k): draws[self.kind]+=1; return op(self,*a,**k)
A.AuxVisualizerWindow.push_audio=push_audio
app = MelangeApplication(); app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
CH=1878
def chunk(loud, i):
    a=array.array("h")
    for n in range(CH):
        v=int(8000*math.sin((i*CH+n)*0.05)) if loud else 0
        a.extend((v, v))
    return a.tobytes()
results=[]; check=lambda label, ok, d="": (results.append(bool(ok)), print(("PASS " if ok else "FAIL ")+label, d, flush=True))
def go(win):
    for k in ("spectrum","vectorscope"): win.lookup_action(W.AUX_WINDOW_ACTIONS[k]).change_state(GLib.Variant("b", True))
    # (phase label, loud, seconds)
    plan=[("sound",True,2),("silence 0-3s",False,3.2),("silence 3s+",False,3),("sound again",True,2)]
    def run_plan(keep, after):
        win.mini_draw_in_silence_row.set_active(keep)
        state={"i":0,"phase":0,"t":time.monotonic()}; rates={}
        draws.clear()
        def tick():
            label,loud,secs=plan[state["phase"]]
            win.forward_audio_to_aux_windows(chunk(loud, state["i"])); state["i"]+=1
            if time.monotonic()-state["t"]>=secs:
                dt=time.monotonic()-state["t"]; rates[label]=draws["spectrum"]/dt; draws.clear()
                state["phase"]+=1; state["t"]=time.monotonic()
                if state["phase"]>=len(plan):
                    after(rates); return False
            return True
        GLib.timeout_add(43, tick)
    def first(rates):
        print("switch off, spectrum frames/s:", {k: round(v,1) for k,v in rates.items()}, flush=True)
        check("draws with sound", rates["sound"] > 10)
        check("still draws in the first 3 s of silence", rates["silence 0-3s"] > 10)
        check("holds the last frame after 3 s of silence", rates["silence 3s+"] < 1)
        check("comes back with sound", rates["sound again"] > 10)
        run_plan(True, second)
    def second(rates):
        print("switch on, spectrum frames/s:", {k: round(v,1) for k,v in rates.items()}, flush=True)
        check("Keep Drawing During Silence keeps drawing", rates["silence 3s+"] > 10)
        win.save_settings() if hasattr(win, "save_settings") else win.schedule_settings_save()
        GLib.timeout_add(1500, finish)
    def finish():
        import json
        d=json.load(open(f"{OUT}/silcfg/melange/settings.json"))
        check("switch is saved", d.get("mini_draw_in_silence") is True, str(d.get("mini_draw_in_silence")))
        print("errors", len(errors), errors[:1]); print("SUMMARY", f"{sum(results)}/{len(results)} passed", flush=True); os._exit(0)
    GLib.timeout_add(1500, lambda: (run_plan(False, first), False)[1])
    return False
app.connect_after("activate", lambda a: GLib.timeout_add(2000, go, a.get_active_window()))
app.run([])
