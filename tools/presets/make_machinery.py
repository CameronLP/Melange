#!/usr/bin/env python3
"""Machinery presets built on martin's "open machinery hazard" (Cream of the Crop).

His cog/rod height map (warp shader), 3D relief projection, smoke and beat-driven
camera are kept; each variant only swaps colours, camera speed and beat flashes
with exact-string edits. Every edit must match exactly once.

Run:  python3 tools/presets/make_machinery.py   (needs the Cream of the Crop pack)
"""
import re
from pathlib import Path

SRC = Path.home() / "Projects/presets-cream-of-the-crop/Geometric/Gears/martin - open machinery hazard.milk"
from categories import CREAM, out_path

TRIG = "per_frame_31=trig = is_beat * bnot(index%6);"
SPEED = "per_frame_32=speed = .35 *pos_z*2 ;"
GLINT = "comp_44=`sun *= .5+.5*tex2D (sampler_noise_hq,sun/4+mov/4);"
COG = "comp_45=`cog = 2*sun*(1+1*cog);"
MIX = "comp_46=`ret = lerp(smoke/2,cog,mask) ;"
FLASH = "comp_50=`ret += (.1+smoke)*(q28%3 <= 1)*flash*float3(0,.5,1);"

# Beat-driven view, shared by every variant: each beat kicks the cogs' spin in a
# random direction and throws the camera into a new tilt/roll that eases back.
BEAT_VIEW = [
    ("per_frame_21=rot1 = rot1 + sin(p1*2)/fps * avg/5;",
     "per_frame_21=kick = max(kick*dec_m, is_beat); sd = if(is_beat, rand(2)*2-1, sd); "
     "rot1 = rot1 + sin(p1*2)/fps * avg/5 + sd*kick*2.5/fps;"),
    ("per_frame_22=rot2 = rot2 + cos(p1*2/3)/fps*avg/5;",
     "per_frame_22=rot2 = rot2 + cos(p1*2/3)/fps*avg/5 - sd*kick*2/fps;"),
    ("per_frame_44=xang =0*cos(dir); yang = 0*sin(dir);",
     "per_frame_44=tx = if(is_beat, (rand(101)/100-.5)*.5, tx*dec_s); ty = if(is_beat, (rand(101)/100-.5)*.5, ty*dec_s); "
     "tr = if(is_beat, (rand(101)/100-.5)*.7, tr*dec_s); xa_ = dec_m*xa_ + (1-dec_m)*tx; ya_ = dec_m*ya_ + (1-dec_m)*ty; "
     "ra_ = dec_m*ra_ + (1-dec_m)*tr; xang = xa_; yang = ya_;"),
    ("per_frame_45=zang = dir__; ;", "per_frame_45=zang = dir__ + ra_;"),
]

VARIANTS = {
    "machinery-forge": dict(
        about=["recoloured as a forge.",
               "Changed: brass/copper cogs (single-channel glints instead of noise-tinted",
               "colour), warm smoke, ember-orange beat flashes instead of blue, a faster",
               "camera, and heading changes every 2nd beat instead of every 6th."],
        edits=[(TRIG, "per_frame_31=trig = is_beat * bnot(index%2);"),
               (SPEED, "per_frame_32=speed = .6 *pos_z*2 ;"),
               (GLINT, "comp_44=`sun *= .5+.5*tex2D (sampler_noise_hq,sun/4+mov/4).x;"),
               (COG, "comp_45=`cog = 2*sun*(1+1*cog)*float3(1.0, 0.72, 0.38);"),
               (MIX, "comp_46=`ret = lerp(smoke/2*float3(0.7, 0.42, 0.25),cog,mask) ;"),
               (FLASH, "comp_50=`ret += (.1+smoke)*(q28%3 <= 1)*flash*float3(1,.45,.1);")],
    ),
    "machinery-steelworks": dict(
        about=["as a steelworks at night.",
               "Changed: cold blued-steel cogs, blue-grey haze, white-blue arc-welder",
               "flashes on the beat, a faster camera that turns on every beat."],
        edits=[(TRIG, "per_frame_31=trig = is_beat;"),
               (SPEED, "per_frame_32=speed = .75 *pos_z*2 ;"),
               (GLINT, "comp_44=`sun *= .5+.5*tex2D (sampler_noise_hq,sun/4+mov/4).x;"),
               (COG, "comp_45=`cog = 2*sun*(1+1*cog)*float3(0.62, 0.72, 0.85);"),
               (MIX, "comp_46=`ret = lerp(smoke/2*float3(0.35, 0.45, 0.6),cog,mask) ;"),
               (FLASH, "comp_50=`ret += (.1+smoke)*(q28%3 <= 1)*flash*float3(0.75,0.9,1.3);")],
    ),
    "machinery-reactor": dict(
        about=["as a reactor hall.",
               "Changed: dark gunmetal cogs, a sickly green haze that swells with the",
               "bass, green Cherenkov-style beat flashes, and a slow, heavy camera that turns every 4th beat."],
        edits=[(TRIG, "per_frame_31=trig = is_beat * bnot(index%4);"),
               (SPEED, "per_frame_32=speed = .25 *pos_z*2 ;"),
               (GLINT, "comp_44=`sun *= .5+.5*tex2D (sampler_noise_hq,sun/4+mov/4).x;"),
               (COG, "comp_45=`cog = 1.6*sun*(1+1*cog)*float3(0.55, 0.6, 0.55);"),
               (MIX, "comp_46=`ret = lerp(smoke/2*float3(0.2, 0.75, 0.35)*(0.8+0.4*bass_att),cog,mask) ;"),
               (FLASH, "comp_50=`ret += (.1+smoke)*(q28%3 <= 1)*flash*float3(0.25,1.2,0.5);")],
    ),
}


def build(name, v):
    src = SRC.read_text(encoding="utf-8", errors="replace")
    for a, b in v["edits"] + BEAT_VIEW:
        assert src.count(a) == 1, (name, a, src.count(a))
        src = src.replace(a, b)
    # martin's trailer lines after the shader's closing brace break projectM's parser
    src = re.sub(r"^comp_\d+=`(written by martin|END)\s*\n", "", src, flags=re.M)
    hdr = [";" + "=" * 76,
           f"; {name}: \"martin - open machinery hazard\" (Cream of the Crop) {v['about'][0]}",
           "; All of martin's rendering is kept: the cog/rod height map drawn in the warp",
           "; shader, the 3D relief projection and lighting in the comp shader, the smoke,",
           "; and the beat-driven camera. Every beat also kicks the cogs' spin and tilts",
           "; and rolls the view, easing back between beats."]
    hdr += ["; " + ln for ln in v["about"][1:]]
    hdr += ["; Generated by tools/presets/make_machinery.py.", ";" + "=" * 76]
    out_path(name).write_text("\n".join(hdr) + "\n" + src)
    print("wrote", name)


if __name__ == "__main__":
    for name, v in VARIANTS.items():
        build(name, v)
