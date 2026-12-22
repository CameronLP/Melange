#!/usr/bin/env python3
"""Generate MilkDrop 2 (.milk) presets from compact specs.

Run:  python3 tools/presets/make_presets.py   -> writes presets/*.milk
Each preset only lists what differs from BASE; waves/shapes/equations/shaders
are filled into the full MilkDrop 2 layout (4 custom waves, 4 custom shapes).
"""
import re
from pathlib import Path

from categories import out_path

BASE = dict(
    fRating=5, fGammaAdj=1.8, fDecay=0.98, fVideoEchoZoom=1, fVideoEchoAlpha=0,
    nVideoEchoOrientation=0, nWaveMode=0, bAdditiveWaves=1, bWaveDots=0, bWaveThick=1,
    bModWaveAlphaByVolume=0, bMaximizeWaveColor=1, bTexWrap=1, bDarkenCenter=0,
    bRedBlueStereo=0, bBrighten=0, bDarken=0, bSolarize=0, bInvert=0,
    fWaveAlpha=0, fWaveScale=1, fWaveSmoothing=0.5, fWaveParam=0,
    fModWaveAlphaStart=0.75, fModWaveAlphaEnd=0.95, fWarpAnimSpeed=1, fWarpScale=1,
    fZoomExponent=1, fShader=0, zoom=1, rot=0, cx=0.5, cy=0.5, dx=0, dy=0, warp=0,
    sx=1, sy=1, wave_r=1, wave_g=1, wave_b=1, wave_x=0.5, wave_y=0.5,
    ob_size=0, ob_r=0, ob_g=0, ob_b=0, ob_a=0, ib_size=0, ib_r=0, ib_g=0, ib_b=0, ib_a=0,
    nMotionVectorsX=12, nMotionVectorsY=9, mv_dx=0, mv_dy=0, mv_l=0.9,
    mv_r=1, mv_g=1, mv_b=1, mv_a=0,
    b1n=0, b2n=0, b3n=0, b1x=1, b2x=1, b3x=1, b1ed=0.25,
)
WAVE = dict(enabled=0, samples=512, sep=0, bSpectrum=0, bUseDots=0, bDrawThick=1,
            bAdditive=1, scaling=1, smoothing=0.5, r=1, g=1, b=1, a=1)
SHAPE = dict(enabled=0, sides=4, additive=1, thickOutline=0, textured=0, num_inst=1,
             x=0.5, y=0.5, rad=0.1, ang=0, tex_ang=0, tex_zoom=1,
             r=1, g=1, b=1, a=1, r2=1, g2=1, b2=1, a2=0,
             border_r=1, border_g=1, border_b=1, border_a=0)

# shared beat detector: vol, isbeat, punch (decays 1 -> 0 after each kick)
BEAT_INIT = ["lastbeat = 0;", "punch = 0;", "hue = 0;"]
BEAT = [
    "vol = (bass_att + mid_att + treb_att)*0.3333;",
    "isbeat = above(bass, bass_att*1.2 + 0.1)*above(time - lastbeat, 0.3);",
    "lastbeat = if(isbeat, time, lastbeat);",
    "punch = max(punch*pow(0.88, 60/max(fps, 10)), isbeat);",
]
# Instant-attack envelopes: bass_att etc. are smoothed and trail the music by a few
# hundred ms; max() with the raw band reacts on the hit and still releases smoothly.
FAST = "bq = max(bass, bass_att); mq = max(mid, mid_att); tq = max(treb, treb_att);"


def sync_frame(lines):
    """Make per-frame code keep time with the music: raw-band attack instead of the
    smoothed *_att, and decays like max(x*0.9, ...) scaled to real time, not frames."""
    if not any(ln in BEAT for ln in lines):
        return lines
    out = []
    for ln in lines:
        if ln not in BEAT:
            ln = re.sub(r"\bbass_att\b", "bq", ln)
            ln = re.sub(r"\bmid_att\b", "mq", ln)
            ln = re.sub(r"\btreb_att\b", "tq", ln)
            ln = re.sub(r"max\((\w+)\*(0\.\d+),", r"max(\1*pow(\2, 60/max(fps, 10)),", ln)
        out.append(ln)
        if ln == BEAT[-1]:
            out.append(FAST)
    return out
L3 = "float3(0.3333, 0.3333, 0.3333)"  # luminance-ish weights, written out for projectM's HLSL parser


def num(v):
    return f"{v:.6f}" if isinstance(v, float) else (str(v) if isinstance(v, int) else v)


def eel(line):
    """EEL (MilkDrop's equation language) has no frac(); HLSL does. Rewrite
    frac(X) as (X - floor(X)) so equations can use it like shaders do."""
    while True:
        j = line.find("frac(")
        if j < 0 or (j > 0 and (line[j - 1].isalnum() or line[j - 1] == "_")):
            return line
        depth, m = 1, j + 5
        while depth:
            depth += (line[m] == "(") - (line[m] == ")")
            m += 1
        arg = line[j + 5:m - 1]
        line = line[:j] + f"(({arg}) - floor({arg}))" + line[m:]


def render(spec):
    p = {**BASE, **spec.get("base", {})}
    ps = spec.get("ps", 2)
    out = ["MILKDROP_PRESET_VERSION=201", f"PSVERSION={ps}", f"PSVERSION_WARP={ps}",
           f"PSVERSION_COMP={ps}", "[preset00]"]
    out += [f"{k}={int(v) if re.match(r'[nb][A-Z]', k) else num(float(v))}" for k, v in p.items()]
    waves = spec.get("waves", [])
    for i in range(4):
        w = {**WAVE, **(waves[i] if i < len(waves) else {})}
        if i < len(waves):
            w["enabled"] = 1
        for k in WAVE:
            v = w[k]
            out.append(f"wavecode_{i}_{k}={num(float(v)) if k in ('scaling','smoothing','r','g','b','a') else int(v)}")
        for j, ln in enumerate(w.get("per_frame", []), 1):
            out.append(f"wave_{i}_per_frame{j}={eel(ln)}")
        for j, ln in enumerate(w.get("per_point", []), 1):
            out.append(f"wave_{i}_per_point{j}={eel(ln)}")
    shapes = spec.get("shapes", [])
    for i in range(4):
        s = {**SHAPE, **(shapes[i] if i < len(shapes) else {})}
        if i < len(shapes):
            s["enabled"] = 1
        for k in SHAPE:
            v = s[k]
            ints = ("enabled", "sides", "additive", "thickOutline", "textured", "num_inst")
            out.append(f"shapecode_{i}_{k}={int(v) if k in ints else num(float(v))}")
        for j, ln in enumerate(s.get("per_frame", []), 1):
            out.append(f"shape_{i}_per_frame{j}={eel(ln)}")
    for key, name in (("init", "per_frame_init_"), ("frame", "per_frame_"), ("pixel", "per_pixel_")):
        lines = spec.get(key, [])
        if key == "frame":
            lines = sync_frame(lines)
        for j, ln in enumerate(lines, 1):
            out.append(f"{name}{j}={eel(ln)}")
    for key in ("warp", "comp"):
        pre = wrap_noise(spec.get(key + "_pre", "").strip("\n"))
        body = (pre.split("\n") + [""] if pre else []) + ["shader_body", "{"] + wrap_noise(spec[key].strip("\n")).split("\n") + ["}"]
        for j, ln in enumerate(body, 1):
            out.append(f"{key}_{j}=`{ln}")
    return "\n".join(out) + "\n"



def wrap_noise(code):
    """projectM 3.1 clamps the noise textures (MilkDrop wraps them). Wrap every
    noise lookup's coordinate in frac() so presets tile the same in both."""
    out, i = [], 0
    key = "tex2D(sampler_"
    while True:
        j = code.find(key, i)
        if j < 0:
            out.append(code[i:]); break
        k = j + len(key)
        name_end = code.find(",", k)
        name = code[k:name_end]
        if "noise" not in name:
            out.append(code[i:k]); i = k; continue
        # find the coordinate argument: from after the comma to the matching ')'
        depth, m = 1, name_end + 1
        while depth:
            c = code[m]
            depth += (c == "(") - (c == ")")
            m += 1
        arg = code[name_end + 1:m - 1].strip()
        out.append(code[i:name_end + 1] + " frac(" + arg + "))")
        i = m
    return "".join(out)

def rainbow(var, phase="0"):
    """per-point r/g/b lines cycling through the hue wheel."""
    return [f"r = 0.5 + 0.5*sin({var} + {phase});",
            f"g = 0.5 + 0.5*sin({var} + {phase} + 2.094);",
            f"b = 0.5 + 0.5*sin({var} + {phase} + 4.189);"]


PRESETS = {}

H21 = "float h21(float2 p) { float3 q = frac(float3(p.x, p.y, p.x)*0.1031); q += dot(q, q.yzx + 33.33); return frac((q.x + q.y)*q.z); }"
SCREEN = "float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);"
LOOKAT = """
float3 camRay(float3 ro, float3 ta, float roll, float2 p, float fl)
{
    float3 fw = normalize(ta - ro);
    float3 rt = normalize(cross(float3(sin(roll), cos(roll), 0), fw));
    float3 up = cross(fw, rt);
    return normalize(fw*fl + rt*p.x + up*p.y);
}"""


# ---------------------------------------------------------------- cool ones
PRESETS["Claude - Ferrofluid Bloom"] = dict(
    base=dict(zoom=0.985, fDecay=0.98),
    init=BEAT_INIT,
    frame=BEAT + [
        "hue = hue + 0.001 + isbeat*0.03;",
        "zoom = 0.985 - 0.02*punch;",
        "rot = 0.02*sin(time*0.13) + 0.01*(treb_att - 1);",
        "q1 = hue; q2 = punch; q3 = vol;",
        "q4 = sin(time*0.3); q5 = cos(time*0.23);",
    ],
    pixel=["rot = rot + 0.06*max(0.5 - rad, 0)*(1 + q2);"],
    waves=[
        dict(samples=512, smoothing=0.7,
             per_frame=["t1 = 0.10 + 0.05*q2;"],
             per_point=["a2 = sample*6.2832;", "r2 = t1 + value1*0.22;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);",
                        "r = 0.9; g = 0.95; b = 1; a = 0.9;"]),
        dict(samples=256, bSpectrum=1, smoothing=0.2,
             per_point=["a2 = sample*6.2832 + time*0.2;", "r2 = 0.05 + min(value1, 1.2)*0.3;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);",
                        "r = 0.6; g = 0.7; b = 1; a = 0.6;"]),
    ],
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret = lerp(ret, GetBlur1(uv), 0.25);
    ret = ret*0.985 - 0.003;
""",
    comp=f"""
    // treat brightness as a height map and light it like polished liquid metal
    float2 d = texsize.zw*3;
    float hx = dot(GetBlur1(uv + float2(d.x, 0)) - GetBlur1(uv - float2(d.x, 0)), {L3});
    float hy = dot(GetBlur1(uv + float2(0, d.y)) - GetBlur1(uv - float2(0, d.y)), {L3});
    float3 n = normalize(float3(-hx*24, -hy*24, 1));
    float3 L = normalize(float3(q4, q5, 0.8));
    float diff = saturate(dot(n, L));
    float3 rf = 2*dot(n, L)*n - L;   // reflect(-L, n), written out
    float spec = pow(saturate(rf.z), 24);
    float h = dot(GetBlur1(uv), {L3});
    float3 base = lerp(float3(0.02, 0.02, 0.05), float3(0.35, 0.4, 0.55), saturate(h*2));
    float3 tint = 0.5 + 0.5*cos(6.2832*(q1 + float3(0, 0.33, 0.67)));
    ret = base*diff + spec*lerp(float3(1, 1, 1), tint, 0.6)*(0.8 + q2);
    ret += tex2D(sampler_main, uv).xyz*tint*0.25;
""",
)

PRESETS["Claude - Hyperspace Tunnel"] = dict(
    base=dict(zoom=1.0, fDecay=0.96),
    init=BEAT_INIT + ["tun = 0;"],
    frame=BEAT + [
        "hue = hue + 0.002 + isbeat*0.05;",
        "tun = tun + 0.006 + 0.02*bass_att + 0.04*punch;",
        "dx = 0.003*sin(time*0.4);",
        "q1 = hue; q2 = punch; q3 = vol;",
        "q4 = time*0.03; q5 = tun;",
    ],
    pixel=["dy = 0.004*sin(x*18 + time*1.7);", "dx = dx + 0.003*cos(y*14 - time*1.3);"],
    waves=[
        dict(per_frame=["t1 = q1*6.2832;"],
             per_point=["x = sample;", "y = 0.3 + value1*0.35;"] + rainbow("t1 + sample*6", "0") + ["a = 1;"]),
        dict(per_frame=["t1 = q1*6.2832 + 3.14;"],
             per_point=["x = sample;", "y = 0.7 + value2*0.35;"] + rainbow("t1 + sample*6", "0") + ["a = 1;"]),
    ],
    shapes=[
        dict(sides=4, num_inst=12, rad=0.012, a=1, a2=1,
             per_frame=["x = rand(1000)*0.001;", "y = rand(1000)*0.001;",
                        "rad = 0.005 + 0.015*q2;", "a = 0.3 + 0.7*q2; a2 = a;"]),
    ],
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret = lerp(ret, GetBlur1(uv), 0.15);
    ret = ret*0.965 - 0.003;
""",
    comp=f"""
    // wrap the feedback image around the inside of an infinite tube
    float2 p = (uv - 0.5)*aspect.xy;
    float r = length(p) + 0.0001;
    float a = atan2(p.y, p.x)/6.2832;
    float s = a*4 + q4;
    float2 t;
    t.x = abs(frac(s*0.5)*2 - 1);
    t.y = abs(frac((0.3/r + q5)*0.5)*2 - 1);
    ret = tex2D(sampler_main, t).xyz + GetBlur2(t)*0.6;
    ret *= saturate(r*3);                                 // depth fog
    ret += float3(0.6, 0.75, 1)*0.012/(r + 0.01)*(0.5 + q3);  // light at the end
    ret = 1 - exp(-ret*1.6);
""",
)

PRESETS["Claude - Acid Lattice"] = dict(
    base=dict(zoom=1.0, fDecay=0.98),
    init=BEAT_INIT,
    frame=BEAT + [
        "hue = hue + 0.003 + isbeat*0.1;",
        "rot = 0.004*sin(time*0.17);",
        "zoom = 1.004 + 0.02*punch;",
        "q1 = hue; q2 = punch; q3 = vol;",
    ],
    pixel=["dx = 0.006*sin(y*31.4 + time*1.3)*(1 + q2);",
           "dy = 0.006*cos(x*31.4 - time*1.1)*(1 + q2);"],
    waves=[
        dict(bSpectrum=1, samples=256, smoothing=0.3,
             per_point=["x = sample;", "y = 0.12 + min(value1, 1.5)*0.3;", "r = 1; g = 0.2; b = 0.9; a = 1;"]),
        dict(per_point=["x = 0.5 + value1*0.35;", "y = sample;", "r = 0.1; g = 1; b = 0.5; a = 1;"]),
    ],
    shapes=[
        dict(sides=4, border_a=1, a=0, a2=0,
             per_frame=["rad = 0.12 + 0.12*q2;", "ang = time*0.7;",
                        "border_r = 0.5 + 0.5*sin(q1*6.28); border_g = 0.5 + 0.5*sin(q1*6.28 + 2); border_b = 1;"]),
    ],
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret += (ret - GetBlur1(uv))*0.25;
    ret = lerp(ret, ret.yzx, 0.03);
    ret = ret*0.975 - 0.004;
""",
    comp=f"""
    // quad mirror, then remap brightness through a cycling cosine palette
    float2 m = abs(uv - 0.5) + 0.5;
    float3 c = tex2D(sampler_main, m).xyz;
    float lum = dot(c, {L3}) + dot(GetBlur1(m), {L3})*0.5;
    float3 pal = 0.5 + 0.5*cos(6.2832*(lum*2 + q1 + float3(0, 0.33, 0.67)));
    ret = pal*saturate(lum*3) + c*0.3;
""",
)

# Flares for both corona presets: a waveform ring and frequency spikes that reach
# far out from the disk (radius 0.12) and grow with the music (q3). The disk
# itself stays the same size.
CORONA_WAVES = [
    dict(samples=512, smoothing=0.3,
         per_point=["a2 = sample*6.2832;", "r2 = 0.13 + abs(value1)*q3*0.3;",
                    "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);",
                    "r = 1; g = 1; b = 1; a = 0.6;"]),
] + [
    dict(samples=256, smoothing=0.2,
         per_point=["odd = above(sample*128 - floor(sample*128), 0.5);",
                    f"a2 = {side}*sample*3.1416 - 1.5708;",
                    "r2 = 0.125 + odd*min(abs(value2)*q3*0.3, 0.32);",
                    "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);",
                    "r = 1; g = 1; b = 1; a = 0.35;"])
    for side in (1, -1)
]

PRESETS["Claude - Solar Corona"] = dict(
    base=dict(zoom=1.035, fDecay=0.97),
    init=BEAT_INIT,
    frame=BEAT + [
        "zoom = 1.035 + 0.02*(bass_att - 1) + 0.05*punch;",
        "rot = 0.006*sin(time*0.11);",
        "amp = 0.4 + 0.6*bass_att + 0.4*mid_att;",
        "q2 = punch; q3 = amp;",
    ],
    pixel=["zoom = zoom + (0.03 + 0.04*q2)*sin(ang*7 + time*0.8)*rad;",
           "rot = rot + (0.01 + 0.02*q3)*sin(ang*3 - time*0.5)*rad;"],
    waves=CORONA_WAVES,
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret = lerp(ret, GetBlur1(uv), 0.3);
    ret = ret*0.955 - 0.004;
""",
    comp=f"""
    // fire palette with an eclipsed sun in the middle (fixed size: it doesn't pulse)
    float v = (dot(tex2D(sampler_main, uv).xyz, {L3}) + dot(GetBlur2(uv), {L3})*0.6)*0.55;
    float3 fire = saturate(float3(v*3, v*3 - 1, v*3 - 2));
    float r = length((uv - 0.5)*aspect.xy);
    float R = 0.12;
    float disk = 1 - smoothstep(R - 0.004, R + 0.004, r);
    ret = fire*(1 - disk) + disk*float3(0.02, 0.01, 0);
    ret += float3(1, 0.8, 0.5)*exp(-abs(r - R)*180)*1.2;
""",
)


# Colour-changing coronas: same flares and fixed-size disk as Solar Corona, new palettes
import copy as _cc
_base = PRESETS["Claude - Solar Corona"]
for _nm, _comp in [
    ("Claude - Solar Corona Shift", f"""
    // one flame colour that drifts round the colour wheel and jumps on the beat
    float v = (dot(tex2D(sampler_main, uv).xyz, {L3}) + dot(GetBlur2(uv), {L3})*0.6)*0.55;
    float3 hue = 0.5 + 0.5*cos(6.2832*(q1 + float3(0, 0.33, 0.67)));
    float vv = smoothstep(0.25, 1.3, v);
    float3 fire = hue*vv*1.5 + saturate(vv*2 - 1.2)*float3(1, 1, 1)*0.7;
    float r = length((uv - 0.5)*aspect.xy);
    float R = 0.12;
    float disk = 1 - smoothstep(R - 0.004, R + 0.004, r);
    ret = fire*(1 - disk) + disk*hue*0.02;
    ret += lerp(hue, float3(1, 1, 1), 0.5)*exp(-abs(r - R)*180)*1.2;
"""),
    ("Claude - Solar Corona Duo", f"""
    // two complementary flame colours, split across the sun and slowly turning
    float v = (dot(tex2D(sampler_main, uv).xyz, {L3}) + dot(GetBlur2(uv), {L3})*0.6)*0.55;
    float2 p = (uv - 0.5)*aspect.xy;
    float r = length(p);
    float an = atan2(p.y, p.x);
    float m = 0.5 + 0.5*sin(an*2 + q1*6.2832*0.5);
    float3 h1 = 0.5 + 0.5*cos(6.2832*(q1 + float3(0, 0.33, 0.67)));
    float3 h2 = 0.5 + 0.5*cos(6.2832*(q1 + 0.5 + float3(0, 0.33, 0.67)));
    float3 hue = lerp(h1, h2, smoothstep(0.3, 0.7, m));
    float vv = smoothstep(0.25, 1.3, v);
    float3 fire = hue*vv*1.5 + saturate(vv*2 - 1.2)*float3(1, 1, 1)*0.7;
    float R = 0.12;
    float disk = 1 - smoothstep(R - 0.004, R + 0.004, r);
    ret = fire*(1 - disk) + disk*hue*0.02;
    ret += lerp(hue, float3(1, 1, 1), 0.5)*exp(-abs(r - R)*180)*1.2;
"""),
]:
    _sp = _cc.deepcopy(_base)
    _sp["frame"] = [ln for ln in _sp["frame"]] + ["hue = hue + 0.0015 + 0.002*treb_att + isbeat*0.09;", "q1 = hue;"]
    _sp["comp"] = _comp
    PRESETS[_nm] = _sp

PRESETS["Claude - Bioluminescent Drift"] = dict(
    base=dict(zoom=1.0, fDecay=0.985),
    init=BEAT_INIT,
    frame=BEAT + [
        "dy = -0.0025;",
        "rot = 0.002*sin(time*0.1);",
        "q2 = punch; q3 = vol;",
        "q4 = 0.5 + 0.25*sin(time*0.11); q5 = 0.5 + 0.22*cos(time*0.07);",
    ],
    waves=[
        dict(bUseDots=1, bDrawThick=1, samples=512, smoothing=0.1,
             per_frame=["t1 = time*0.013; t2 = time*0.021;"],
             per_point=["x = frac(sample*7.31 + t1 + value1*0.02);",
                        "y = frac(sample*3.17 + t2);",
                        "r = 0.2 + 0.3*sin(sample*40); g = 0.9; b = 1;",
                        "a = min(abs(value1)*3, 1);"]),
        dict(samples=256, smoothing=0.8,
             per_frame=["t1 = q4; t2 = q5;"],
             per_point=["x = t1 + 0.04*sin(sample*9 + time*2)*sample + value1*0.05*sample;",
                        "y = t2 - 0.08 - sample*0.3;",
                        "r = 0.6; g = 0.3; b = 1; a = 0.7*(1 - sample);"]),
    ],
    shapes=[
        dict(sides=40, rad=0.08, r=0.4, g=1, b=1, a=0.35, r2=0.2, g2=0.3, b2=1, a2=0,
             border_a=0.4, border_r=0.6, border_g=1, border_b=1,
             per_frame=["x = q4; y = q5;", "rad = 0.06 + 0.04*q2 + 0.01*sin(time*3);"]),
    ],
    warp=f"""
    // gentle curl flow, like drifting water
    float2 d = texsize.zw*10;
    float hx = dot(GetBlur2(uv + float2(d.x, 0)) - GetBlur2(uv - float2(d.x, 0)), {L3});
    float hy = dot(GetBlur2(uv + float2(0, d.y)) - GetBlur2(uv - float2(0, d.y)), {L3});
    ret = tex2D(sampler_main, uv + float2(-hy, hx)*0.01).xyz;
    ret = ret*0.985 - 0.002;
""",
    comp="""
    ret = tex2D(sampler_main, uv).xyz + GetBlur2(uv)*0.9;
    ret *= float3(0.55, 1, 1.15);
    ret = 1 - exp(-ret*1.6);
    ret *= 1 - 1.2*dot(uv - 0.5, uv - 0.5);
""",
)

PRESETS["Claude - Glitch Prism"] = dict(
    base=dict(zoom=1.02, rot=0.01, fDecay=0.97),
    init=BEAT_INIT,
    frame=BEAT + [
        "hue = hue + 0.004 + isbeat*0.15;",
        "zoom = 1.02 + 0.04*punch;",
        "rot = 0.01 + 0.04*punch*sign(sin(lastbeat*13));",
        "dx = 0.01*punch*sin(time*50);",
        "q1 = hue; q2 = punch;",
    ],
    waves=[
        dict(per_frame=["t1 = q1*6.2832;"],
             per_point=["x = sample;", "y = 0.5 + value1*0.4;"] + rainbow("t1", "sample*3") + ["a = 1;"]),
    ],
    shapes=[
        dict(sides=3, num_inst=3, border_a=1, a=0.15, a2=0,
             per_frame=["rad = 0.1 + 0.08*instance + 0.06*q2;",
                        "ang = time*(0.3 + 0.2*instance)*if(equal(instance, 1), -1, 1);",
                        "r = 0.5 + 0.5*sin(q1*6.28 + instance*2); g = 0.5 + 0.5*sin(q1*6.28 + instance*2 + 2); b = 1;",
                        "border_r = r; border_g = g; border_b = b;"]),
    ],
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret += (ret - GetBlur1(uv))*0.3;
    ret = ret*0.97 - 0.004;
""",
    comp="""
    // datamosh blocks + RGB split + scanlines, all driven by the beat
    float2 cells = float2(24, 14);
    float2 b = floor(uv*cells)/cells;
    float n = frac(sin(dot(b + floor(time*8), float2(12.9898, 78.233)))*43758.5453);
    float2 u2 = uv + float2((n - 0.5)*0.12*q2*step(0.55, n), 0);
    float o = 0.004 + 0.02*q2;
    ret.x = tex2D(sampler_main, u2 + float2(o, 0)).x;
    ret.y = tex2D(sampler_main, u2).y;
    ret.z = tex2D(sampler_main, u2 - float2(o, 0)).z;
    ret += GetBlur1(u2)*0.4;
    ret *= 0.85 + 0.15*sin(uv.y*texsize.y*1.5);
""",
)

# ------------------------------------------- iTunes-classic style (smoky, rainbow, mirrored)
CLASSIC_COMP = """
    // soft glow, slow rainbow wash, horizontal mirror like the old desktop visualizers
    float2 m = float2(0.5 - abs(uv.x - 0.5), uv.y);
    ret = tex2D(sampler_main, m).xyz + GetBlur1(m)*0.5 + GetBlur2(m)*0.4;
    ret = 1 - exp(-ret*1.5);
"""
CLASSIC_WARP = """
    // smoke: blend toward blur so trails billow and soften
    ret = lerp(tex2D(sampler_main, uv).xyz, GetBlur1(uv), 0.45);
    ret = ret*0.972 - 0.002;
"""

PRESETS["Classic - Smoke Lines"] = dict(
    base=dict(zoom=1.02, warp=1.2, fWarpAnimSpeed=0.8, fWarpScale=1.5),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002;", "zoom = 1.02 + 0.015*punch;", "q1 = hue;"],
    waves=[
        dict(smoothing=0.75, per_frame=["t1 = q1*6.2832;"],
             per_point=["x = sample;", "y = 0.5 + value1*0.3;"] + rainbow("t1", "0") + ["a = 1;"]),
        dict(smoothing=0.75, per_frame=["t1 = q1*6.2832 + 2.5;"],
             per_point=["x = sample;", "y = 0.5 - value2*0.3;"] + rainbow("t1", "0") + ["a = 1;"]),
    ],
    warp=CLASSIC_WARP,
    comp=CLASSIC_COMP,
)

PRESETS["Classic - Twin Spinners"] = dict(
    base=dict(zoom=1.03, rot=0.02, warp=0.6),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0015 + isbeat*0.02;",
                  "rot = 0.02 + 0.02*(treb_att - 1);", "zoom = 1.03 + 0.02*punch;",
                  "q1 = hue; q6 = time*0.7;"],
    waves=[
        dict(smoothing=0.6, per_frame=["t1 = q6; t2 = q1*6.2832;"],
             per_point=["s = (sample - 0.5)*0.9; v = value1*0.15;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "0") + ["a = 1;"]),
        dict(smoothing=0.6, per_frame=["t1 = -q6*1.3; t2 = q1*6.2832 + 3.14;"],
             per_point=["s = (sample - 0.5)*0.9; v = value2*0.15;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "0") + ["a = 1;"]),
    ],
    warp=CLASSIC_WARP,
    comp="""
    ret = tex2D(sampler_main, uv).xyz + GetBlur1(uv)*0.5 + GetBlur2(uv)*0.4;
    ret = 1 - exp(-ret*1.5);
""",
)

PRESETS["Classic - Ring Pulse"] = dict(
    base=dict(zoom=1.04, fDecay=0.97),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.08;", "rot = 0.005*sin(time*0.2);",
                  "q1 = hue; q2 = punch;"],
    waves=[
        dict(bUseDots=1, samples=256, smoothing=0.5, per_frame=["t1 = q1*6.2832;"],
             per_point=["a2 = sample*6.2832;", "r2 = 0.15 + value1*0.08;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6.2832") + ["a = 1;"]),
    ],
    shapes=[
        dict(sides=48, a=0, a2=0, border_a=1, thickOutline=1,
             per_frame=["rad = 0.05 + 0.25*(1 - q2);", "border_a = q2;",
                        "border_r = 0.6 + 0.4*sin(q1*6.28); border_g = 0.6 + 0.4*sin(q1*6.28 + 2); border_b = 0.6 + 0.4*sin(q1*6.28 + 4);"]),
    ],
    warp=CLASSIC_WARP,
    comp="""
    // four-way mirror, pastel glow
    float2 m = abs(uv - 0.5) + 0.5;
    ret = tex2D(sampler_main, m).xyz + GetBlur1(m)*0.6 + GetBlur2(m)*0.4;
    ret = 1 - exp(-ret*1.4);
    ret = lerp(ret, float3(1, 1, 1)*dot(ret, float3(0.3333, 0.3333, 0.3333)), 0.15);
""",
)

PRESETS["Classic - Lava Ribbons"] = dict(
    base=dict(zoom=1.0, dy=-0.003, warp=2.0, fWarpAnimSpeed=0.6, fWarpScale=2.0),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0015;", "warp = 1.5 + 1.5*mid_att;", "q1 = hue;"],
    waves=[
        dict(smoothing=0.8, per_frame=[f"t1 = q1*6.2832 + {k*2.1};", f"t3 = {0.25 + k*0.25};"],
             per_point=[f"x = sample;",
                        f"y = t3 + 0.08*sin(sample*{6+k*3} + time*{0.7+k*0.3}) + value1*0.12;"]
                       + rainbow("t1", "sample*2") + ["a = 0.9;"])
        for k in range(3)
    ],
    warp=CLASSIC_WARP,
    comp=CLASSIC_COMP,
)


HASH = "float hash(float2 p) { return frac(sin(dot(p, float2(127.1, 311.7)))*43758.5453); }"
GLOW_COMP = """
    ret = tex2D(sampler_main, uv).xyz + GetBlur1(uv)*0.5 + GetBlur2(uv)*0.4;
"""

# ---------------------------------------------------------------- flying through stuff
PRESETS["Claude - City Lights Flyover"] = dict(
    ps=3,
    init=BEAT_INIT + ["px = 0; pz = 0.5; hd = 0; yaw = 0; turnq = 0; lastturn = 0;"],
    frame=BEAT + [
        # streets run along integer x and z; hd = heading 0:+z 1:+x 2:-z 3:-x
        "spd = 0.02 + 0.018*bass_att + 0.04*punch;",
        "turnq = if(equal(turnq, 0)*(isbeat*below(rand(100), 35) + above(time - lastturn, 7)), if(below(rand(100), 50), -1, 1), turnq);",
        "hx = equal(hd, 1) - equal(hd, 3); hz = equal(hd, 0) - equal(hd, 2);",
        "along = px*hx + pz*hz; nexti = floor(along) + 1;",
        "xing = above(along + spd, nexti)*bnot(equal(turnq, 0));",
        "d1 = if(xing, nexti - along, spd);",
        "px = px + hx*d1; pz = pz + hz*d1;",
        "hd = if(xing, (hd + turnq + 4) % 4, hd);",
        "lastturn = if(xing, time, lastturn); turnq = if(xing, 0, turnq);",
        "hx = equal(hd, 1) - equal(hd, 3); hz = equal(hd, 0) - equal(hd, 2);",
        "d2 = if(xing, spd - d1, 0);",
        "px = px + hx*d2; pz = pz + hz*d2;",
        "px = if(equal(hx, 0), floor(px + 0.5), px); pz = if(equal(hz, 0), floor(pz + 0.5), pz);",
        "dyaw = hd*1.5708 - yaw; dyaw = dyaw - 6.2832*floor((dyaw + 3.1416)/6.2832);",
        "yaw = yaw + dyaw*0.1;",
        "bob = sin(time*0.13);",
        "q1 = px; q2 = 0.35 + 0.5*bob*bob; q3 = pz; q4 = yaw; q5 = -dyaw*0.25;",
    ],
    warp_pre=HASH + """
float bh(float2 id) { float h = hash(id); return (h < 0.12) ? 0.0 : 0.4 + 3.5*h*h; }
float map(float3 pos)
{
    float2 q = frac(pos.xz) - 0.5;
    float h = bh(floor(pos.xz));
    float3 d = abs(float3(q.x, pos.y - h*0.5, q.y)) - float3(0.3, h*0.5, 0.3);
    float b = length(max(d, 0)) + min(max(d.x, max(d.y, d.z)), 0);
    return min(b, pos.y);
}""",
    warp="""
    // camera drives the street grid (streets on integer x/z), banking into each turn
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float roll = q5;
    p = float2(p.x*cos(roll) - p.y*sin(roll), p.x*sin(roll) + p.y*cos(roll));
    float3 ro = float3(q1, q2, q3);
    float3 fw = float3(sin(q4), 0, cos(q4));
    float3 rt = float3(cos(q4), 0, -sin(q4));
    float3 rd = normalize(fw*1.3 + rt*p.x + float3(0, 1, 0)*(p.y - 0.12));
    float t = 0.05;
    float3 pos = ro;
    for (int i = 0; i < 80; i++) {
        pos = ro + rd*t;
        float d = map(pos);
        if (d < 0.002 || t > 28) break;
        t += min(d, 0.2 + t*0.03);
    }
    float3 col = lerp(float3(0.10, 0.03, 0.16), float3(0.01, 0.01, 0.04), saturate(rd.y*3));
    col += step(0.997, hash(floor(p*300)))*0.6*saturate(rd.y*4);
    if (t < 28) {
        float2 id = floor(pos.xz);
        float h = bh(id);
        if (pos.y < 0.004) {
            // streets with two lanes of traffic each way
            float sx = frac(pos.x + 0.5) - 0.5;
            float sz = frac(pos.z + 0.5) - 0.5;
            float onX = step(abs(sx), 0.18);
            float onZ = step(abs(sz), 0.18);
            col = float3(0.03, 0.03, 0.06);
            float dir = sign(sx);
            float k = pos.z*3 + dir*time*3;
            float car = step(0.8, hash(float2(floor(k), floor(pos.x + 0.5) + dir)))*step(0.3, frac(k));
            float lane = 1 - smoothstep(0.02, 0.05, abs(abs(sx) - 0.08));
            col += onX*lane*car*lerp(float3(1, 0.15, 0.1), float3(1, 0.95, 0.8), step(0, dir))*1.5;
            float dir2 = sign(sz);
            float k2 = pos.x*3 + dir2*time*2.4;
            float car2 = step(0.82, hash(float2(floor(k2), floor(pos.z + 0.5)*3 + dir2)))*step(0.3, frac(k2));
            float lane2 = 1 - smoothstep(0.02, 0.05, abs(abs(sz) - 0.08));
            col += onZ*lane2*car2*float3(0.6, 0.5, 1)*1.2;
            col += onX*(1 - smoothstep(0.004, 0.01, abs(sx)))*step(0.5, frac(pos.z*4))*0.15;
        } else {
            // towers: lit windows (blue + some warm), red roof beacons
            float2 q = frac(pos.xz) - 0.5;
            float u = (abs(q.x) > abs(q.y)) ? pos.z : pos.x;
            float2 w = float2(u*10, pos.y*7);
            float2 wf = frac(w);
            float win = step(0.25, wf.x)*step(wf.x, 0.75)*step(0.3, wf.y)*step(wf.y, 0.8);
            float lit = step(0.55, hash(floor(w) + id*17.3));
            float3 wc = lerp(float3(0.35, 0.45, 1.0), float3(1.0, 0.75, 0.45), step(0.8, hash(floor(w) + id*3.1)));
            col = float3(0.03, 0.02, 0.07) + win*lit*wc*(0.8 + 0.6*bass);
            float beacon = step(h - 0.005, pos.y)*(1 - smoothstep(0.03, 0.06, length(q)))*step(0.5, frac(time*0.8 + hash(id)))*step(2.0, h);
            col += beacon*float3(2, 0.2, 0.2);
        }
        col = lerp(float3(0.12, 0.05, 0.2), col, exp(-t*0.09));
    }
    ret = lerp(col, tex2D(sampler_main, uv).xyz, 0.35);
""",
    comp=GLOW_COMP,
)

PRESETS["Claude - Starfield Warp"] = dict(
    base=dict(zoom=1.04, fDecay=1.0),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.001 + isbeat*0.05;",
                  "zoom = 1.035 + 0.03*bass_att + 0.15*punch;",
                  "rot = 0.003*sin(time*0.1);", "q1 = hue; q3 = punch;"],
    pixel=["zoom = zoom + 0.08*rad;"],
    warp="""
    // stars are born as single pixels; the outward zoom stretches them into streaks
    ret = tex2D(sampler_main, uv).xyz*0.965 - 0.002;
    float2 cell = floor(uv*texsize.xy/2);
    float3 hq = frac(float3(cell.xy, frac(time*7.31)*311)*0.1031);
    hq += dot(hq, hq.yzx + 33.33);
    float n = frac((hq.x + hq.y)*hq.z);
    float rr = length((uv - 0.5)*aspect.xy);
    float3 sc = lerp(float3(0.6, 0.8, 1), 0.5 + 0.5*cos(6.2832*(q1 + float3(0, 0.33, 0.67))), 0.6);
    ret += sc*step(0.9985 - 0.002*q3, n)*saturate(rr*6)*2;
""",
    comp="""
    float2 c = uv - 0.5;
    ret.x = tex2D(sampler_main, 0.5 + c*1.006).x;
    ret.y = tex2D(sampler_main, uv).y;
    ret.z = tex2D(sampler_main, 0.5 + c*0.994).z;
    ret += GetBlur1(uv)*0.8 + GetBlur2(uv)*0.5;
    ret += float3(0.5, 0.6, 1)*0.004/(length(c*aspect.xy) + 0.01)*(1 + 2*q3);
""",
)

PRESETS["Claude - Neon Grid Flyover"] = dict(
    base=dict(fDecay=0.9),
    init=BEAT_INIT + ["fly = 0;"],
    frame=BEAT + ["hue = hue + 0.0015 + isbeat*0.1;",
                  "fly = fly + 0.03 + 0.04*bass_att + 0.1*punch;", "q1 = fly; q2 = hue; q3 = punch;"],
    waves=[dict(smoothing=0.6, per_frame=["t1 = q2*6.2832;"],
                per_point=["x = sample;", "y = 0.84 + value1*0.08;"] + rainbow("t1", "sample*4") + ["a = 0.8;"])],
    warp="""
    ret = lerp(tex2D(sampler_main, uv).xyz, GetBlur1(uv), 0.3)*0.88 - 0.004;
""",
    comp="""
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float hz = 0.02;
    float3 hc = 0.5 + 0.5*cos(6.2832*(q2 + float3(0, 0.33, 0.67)));
    float3 hc2 = 0.5 + 0.5*cos(6.2832*(q2 + 0.5 + float3(0, 0.33, 0.67)));
    float3 col = lerp(float3(0.10, 0.02, 0.15), float3(0.01, 0.0, 0.04), saturate((p.y - hz)*3));
    // striped sun
    float2 sp = p - float2(0, hz + 0.16);
    float sr = length(sp);
    float stripes = saturate(step(0.0, sin((p.y - hz)*120 + time*2)) + step(0.12, p.y - hz));
    col += (1 - smoothstep(0.17, 0.175, sr))*stripes*lerp(hc2, float3(1, 0.9, 0.4), saturate((p.y - hz)*4))*(1 + 0.4*q3);
    col += hc2*0.02/(sr + 0.05);
    // mountains that swell with the bass
    float mh = hz + 0.05 + 0.04*sin(p.x*7 + 1) + 0.025*sin(p.x*17 + 2)*(1 + 0.5*bass_att) + 0.01*sin(p.x*41);
    float mtn = step(p.y, mh)*step(hz, p.y);
    col = lerp(col, float3(0.02, 0.01, 0.05) + hc*0.3*exp(-abs(p.y - mh)*80), mtn);
    // the grid floor rushing toward you
    if (p.y < hz) {
        float dz = hz - p.y;
        float z = 0.25/dz;
        float2 g = float2(p.x*z, z + q1);
        float2 gd = abs(frac(g) - 0.5);
        float lw = min(0.45, 0.03 + 0.012*z);
        float lv = smoothstep(0.5 - lw, 0.5, gd.x);
        float lh = smoothstep(0.5 - lw, 0.5, gd.y);
        col = float3(0.03, 0.0, 0.06) + (hc*lv + hc2*lh)*exp(-z*0.07)*(1 + q3);
        col += hc2*0.3*exp(-dz*25);
    }
    ret = col + tex2D(sampler_main, uv).xyz + GetBlur1(uv)*0.5;
""",
)

PRESETS["Claude - Nebula Flythrough"] = dict(
    ps=3,
    base=dict(fDecay=1.0),
    init=BEAT_INIT + ["fly = 0;"],
    frame=BEAT + ["hue = hue + 0.0004 + isbeat*0.01;",
                  "fly = fly + 0.018 + 0.01*bass_att + 0.05*punch;",
                  "q1 = fly; q2 = hue; q3 = punch; q4 = 0.25*sin(time*0.05); q5 = min(bass_att, 2);"],
    warp_pre="""
float h21(float2 p) { return frac(sin(dot(p, float2(12.9898, 78.233)))*43758.5453); }
float nv(float3 p) { return tex3D(sampler_noisevol_hq, frac(p)).x; }
float fbm(float3 p) { return nv(p)*0.6 + nv(p*2.03 + 0.31)*0.3 + nv(p*4.1 + 0.67)*0.1; }
float3 starpos(float k) { return float3(1.6*sin(k*2.3) + 0.8*sin(k*0.7), 1.0*cos(k*1.7), k*5); }
""",
    warp="""
    // volumetric nebula: march through 3D noise, emission gas plus absorbing dust,
    // lit by stars embedded along the flight path
    float2 p = float2((uv_orig.x - 0.5)*texsize.x/texsize.y, 0.5 - uv_orig.y);
    float cr = cos(q4), sr = sin(q4);
    p = float2(p.x*cr - p.y*sr, p.x*sr + p.y*cr);
    float3 ro = float3(0.5*sin(q1*0.11), 0.35*cos(q1*0.09), q1);
    float3 rd = normalize(float3(p, 1.1));
    float3 col = 0;
    float T = 1;
    float t = 0.05 + 0.1*h21(uv_orig*texsize.xy + frac(time*7.3)*91);
    float k0 = floor(ro.z/5) + 1;
    for (int i = 0; i < 30; i++) {
        float3 pos = ro + rd*t;
        float3 q = pos*0.16;
        float big = nv(pos*0.035 + 0.45);
        float gas = saturate((fbm(q) - 0.9 + 0.75*smoothstep(0.3, 0.7, big))*3.5)*saturate(t*0.7);
        gas *= gas;
        float dust = saturate((fbm(q*1.3 + 5.3) - 0.5)*6);
        float mixv = nv(pos*0.045 + 0.2);
        float3 em = lerp(float3(1.0, 0.18, 0.28), float3(0.15, 0.75, 0.85), smoothstep(0.35, 0.65, mixv));
        em = lerp(em, float3(1.0, 0.7, 0.25), smoothstep(0.6, 0.8, nv(pos*0.07 + 0.6))*0.6);
        float hot = 0;
        for (int s = 0; s < 3; s++) {
            float3 d = pos - starpos(k0 + s);
            hot += 1.2/(1 + dot(d, d)*1.5);
        }
        em = em*(0.55 + hot) + float3(1, 0.95, 0.9)*hot*hot*0.15;
        float dt = 0.11 + t*0.035;
        col += T*gas*em*dt*(1.6 + 0.4*q5);
        T *= exp(-(gas*0.7 + dust*2.2)*dt);
        t += dt;
    }
    // background stars and the embedded stars themselves
    float2 sc = rd.xy/rd.z*90 + ro.xy*3;
    float st = step(0.9965, h21(floor(sc)))*(0.4 + 0.6*h21(floor(sc) + 3.1));
    col += T*st*float3(0.9, 0.95, 1);
    for (int s = 0; s < 3; s++) {
        float3 c = starpos(k0 + s) - ro;
        float tc = max(dot(c, rd), 0.01);
        float dm = length(c - rd*tc);
        float glare = 0.0012/(dm*dm + 0.0002) + 0.006/(dm + 0.03) + 0.002*saturate(1 - abs(dm*60 - 0)*0);
        col += float3(1.0, 0.92, 0.85)*glare*saturate(2 - tc*0.12)*(1 + 0.6*q3);
    }
    col = 1 - exp(-col*1.6);
    // blend with the last frame: averages out the ray-march dither
    ret = lerp(tex2D(sampler_main, uv_orig).xyz, col, 0.4);
""",
    comp="""
    float3 c = tex2D(sampler_main, uv).xyz;
    ret = c*1.1 + GetBlur1(uv)*0.12 + GetBlur2(uv)*0.15 + GetBlur3(uv)*0.12;
""",
)

# ---------------------------------------------------------------- colour-cycling corona
PRESETS["Claude - Solar Corona Prism"] = dict(
    base=dict(zoom=1.035, fDecay=0.97),
    init=BEAT_INIT,
    frame=BEAT + [
        "hue = hue + 0.003 + isbeat*0.12;",
        "zoom = 1.035 + 0.02*(bass_att - 1) + 0.05*punch;",
        "rot = 0.006*sin(time*0.11);",
        "amp = 0.4 + 0.6*bass_att + 0.4*mid_att;",
        "q1 = hue; q2 = punch; q3 = amp;",
    ],
    pixel=["zoom = zoom + (0.03 + 0.04*q2)*sin(ang*7 + time*0.8)*rad;",
           "rot = rot + (0.01 + 0.02*q3)*sin(ang*3 - time*0.5)*rad;"],
    waves=CORONA_WAVES,
    warp="""
    ret = tex2D(sampler_main, uv).xyz;
    ret = lerp(ret, GetBlur1(uv), 0.3);
    ret = ret*0.955 - 0.004;
""",
    comp=f"""
    // same flares, but the palette spins around the sun and jumps on every beat
    float v = (dot(tex2D(sampler_main, uv).xyz, {L3}) + dot(GetBlur2(uv), {L3})*0.6)*0.55;
    float2 p = (uv - 0.5)*aspect.xy;
    float r = length(p);
    float an = atan2(p.y, p.x);
    float3 pal = 0.5 + 0.5*cos(6.2832*(q1 + an*0.159 + v*0.6 + float3(0, 0.33, 0.67)));
    float3 flare = pal*saturate(v*2.5) + saturate(v*3 - 2)*float3(1, 1, 1);
    float R = 0.12;
    float disk = 1 - smoothstep(R - 0.004, R + 0.004, r);
    ret = flare*(1 - disk) + disk*pal*0.03;
    ret += (0.5 + 0.5*cos(6.2832*(q1 + 0.5 + float3(0, 0.33, 0.67))))*exp(-abs(r - R)*180)*1.3;
""",
)

# ---------------------------------------------------------------- more iTunes-classic style
PRESETS["Classic - Kaleido Bloom"] = dict(
    base=dict(zoom=1.05, rot=0.03),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0025 + isbeat*0.05;", "zoom = 1.04 + 0.03*punch;",
                  "rot = 0.03*sin(time*0.15);", "q1 = hue; q6 = time*0.9;"],
    waves=[
        dict(bUseDots=1, samples=256, per_frame=["t1 = q1*6.2832;"],
             per_point=["a2 = sample*6.2832;", "r2 = 0.08 + value1*0.1;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6.2832") + ["a = 1;"]),
        dict(smoothing=0.7, per_frame=["t1 = q6; t2 = q1*6.2832 + 2;"],
             per_point=["s = (sample - 0.5)*0.6; v = value1*0.1;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "sample*3") + ["a = 1;"]),
    ],
    warp=CLASSIC_WARP,
    comp="""
    // eight-way kaleidoscope
    float2 p = (uv - 0.5)*aspect.xy;
    float r = length(p);
    float a = atan2(p.y, p.x) + 31.4159;
    float seg = 0.7854;
    a = abs(a - seg*floor(a/seg) - seg*0.5);
    float2 k = r*float2(cos(a), sin(a))*aspect.zw + 0.5;
    ret = tex2D(sampler_main, k).xyz + GetBlur1(k)*0.6 + GetBlur2(k)*0.5;
    ret = 1 - exp(-ret*1.5);
""",
)

PRESETS["Classic - Light Ribbons"] = dict(
    base=dict(zoom=0.975, rot=0.015),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.03;", "zoom = 0.975 - 0.02*punch;",
                  "rot = 0.015 + 0.02*(treb_att - 1);", "q1 = hue; q6 = time*0.5;"],
    waves=[
        dict(smoothing=0.75, per_frame=[f"t1 = q6 + {k*2.094:.3f}; t2 = q1*6.2832 + {k*2.094:.3f};"],
             per_point=["s = (sample - 0.5)*0.85; v = value1*0.12;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "sample*2") + ["a = 1;"])
        for k in range(3)
    ],
    warp=CLASSIC_WARP,
    comp=GLOW_COMP + "    ret = 1 - exp(-ret*1.5);\n",
)


# ---------------------------------------------------------------- iTunes Classic tribute
# One preset that keeps changing configuration on its own, like the old iTunes
# visualizer: symmetry mode (q8) and waveform style (q9) each cycle on their own clock.
_sel = lambda mode: f"t3 = equal(q9, {mode});"
PRESETS["Classic - iTunes Classic"] = dict(
    base=dict(zoom=1.03, rot=0.02),
    init=BEAT_INIT + ["spin = 0;"],
    frame=BEAT + [
        "hue = hue + 0.0018 + isbeat*0.04;",
        "q8 = int(time/14) % 4;",
        "q9 = int(time/9) % 3;",
        "zoom = 1.025 + 0.03*punch + 0.01*(bass_att - 1);",
        "rot = 0.018*sign(sin(time*0.11 + 0.5)) + 0.01*(treb_att - 1);",
        "spin = spin + 0.012 + 0.03*punch;",
        "q1 = hue; q2 = punch; q6 = spin;",
    ],
    waves=[
        # spiky ring
        dict(samples=512, smoothing=0.5, per_frame=["t1 = q1*6.2832; t2 = 0.1 + 0.03*q2;", _sel(0)],
             per_point=["a2 = sample*6.2832 + q6;", "r2 = t2 + value1*0.12;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6.2832") + ["a = t3;"]),
        # twin propellers
        dict(smoothing=0.7, per_frame=["t1 = q6; t2 = q1*6.2832;", _sel(1)],
             per_point=["s = (sample - 0.5)*0.8; v = value1*0.12;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "0") + ["a = t3;"]),
        dict(smoothing=0.7, per_frame=["t1 = q6 + 1.5708; t2 = q1*6.2832 + 3.14;", _sel(1)],
             per_point=["s = (sample - 0.5)*0.8; v = value2*0.12;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "0") + ["a = t3;"]),
        # scope line with dots
        dict(bUseDots=1, samples=256, smoothing=0.6, per_frame=["t1 = q1*6.2832 + 1;", _sel(2)],
             per_point=["x = 0.15 + sample*0.7;", "y = 0.5 + value1*0.25;"]
                       + rainbow("t1", "sample*3") + ["a = t3;"]),
    ],
    shapes=[
        # sparks thrown outward from the centre
        dict(sides=12, num_inst=10, rad=0.008, a=1, a2=0,
             per_frame=["k = frac(time*0.35 + instance*0.1);",
                        "an = instance*2.39996 + q6*0.5;",
                        "x = 0.5 + k*0.45*cos(an); y = 0.5 + k*0.45*sin(an);",
                        "rad = 0.004 + 0.012*k + 0.01*q2;",
                        "r = 0.5 + 0.5*sin(q1*6.28 + instance); g = 0.5 + 0.5*sin(q1*6.28 + instance + 2.094); b = 0.5 + 0.5*sin(q1*6.28 + instance + 4.189);",
                        "r2 = r; g2 = g; b2 = b; a = 1 - k;"]),
    ],
    warp=CLASSIC_WARP,
    comp="""
    // symmetry mode cycles: 0 four-way, 1 left-right, 2 none, 3 eight-way kaleidoscope
    float2 k = uv;
    if (q8 < 0.5) k = abs(uv - 0.5) + 0.5;
    else if (q8 < 1.5) k = float2(abs(uv.x - 0.5) + 0.5, uv.y);
    else if (q8 > 2.5) {
        float2 p = (uv - 0.5)*aspect.xy;
        float r = length(p);
        float a = atan2(p.y, p.x) + 31.4159;
        float seg = 0.7854;
        a = abs(a - seg*floor(a/seg) - seg*0.5);
        k = r*float2(cos(a), sin(a))*aspect.zw + 0.5;
    }
    ret = tex2D(sampler_main, k).xyz + GetBlur1(k)*0.5 + GetBlur2(k)*0.45;
    ret = 1 - exp(-ret*1.5);
""",
)


# ---------------------------------------------------------------- iTunes Classic configurations
# The old iTunes visualizer mixed a waveform "form", a flow "effect" and a colour
# map. Each preset below is one such combination. classic_react() (applied to
# every "Classic - " preset at the end) scales the waveforms by the music and
# adds the beat kick and flash.
def mirror(kind):
    if kind == "lr":
        return "float2 k = float2(abs(uv.x - 0.5) + 0.5, uv.y);"
    if kind == "quad":
        return "float2 k = abs(uv - 0.5) + 0.5;"
    if kind.startswith("kal"):
        n = int(kind[3:])
        return f"""float2 p = (uv - 0.5)*aspect.xy;
    float r = length(p);
    float a = atan2(p.y, p.x) + 31.4159;
    float seg = {6.2832 / n:.5f};
    a = abs(a - seg*floor(a/seg) - seg*0.5);
    float2 k = r*float2(cos(a), sin(a))*aspect.zw + 0.5;"""
    return "float2 k = uv;"


def classic_comp(kind, extra=""):
    return f"""
    {mirror(kind)}
    ret = tex2D(sampler_main, k).xyz + GetBlur1(k)*0.55 + GetBlur2(k)*0.45;{extra}
    ret = 1 - exp(-ret*1.6);
"""


def classic_warp(decay=0.972, smoke=0.45):
    return f"""
    ret = lerp(tex2D(sampler_main, uv).xyz, GetBlur1(uv), {smoke});
    ret = ret*{decay} - 0.002;
"""


SPOKE = ["s = (sample - 0.5)*0.9; v = value1*0.12;",
         "x = 0.5 + (s*cos(t1) - v*sin(t1));",
         "y = 0.5 + s*sin(t1) + v*cos(t1);"]

PRESETS["Classic - Spectrum Rings"] = dict(
    base=dict(zoom=1.04, fDecay=0.98),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.06;", "zoom = 1.035;",
                  "rot = 0.01*sin(time*0.3);", "q1 = hue;"],
    waves=[
        # frequency spectrum bent into a ring; the mirror makes it symmetric
        dict(bSpectrum=1, samples=512, smoothing=0.3, per_frame=["t1 = q1*6.2832;"],
             per_point=["a2 = sample*3.1416 - 1.5708;", "r2 = 0.06 + min(value1*0.2, 0.32);",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*4") + ["a = 1;"]),
        dict(samples=512, smoothing=0.6, per_frame=["t1 = q1*6.2832 + 3.14;"],
             per_point=["a2 = sample*6.2832;", "r2 = 0.2 + value1*0.06;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "0") + ["a = 0.7;"]),
    ],
    warp=classic_warp(0.955, 0.35),
    comp=classic_comp("lr"),
)

PRESETS["Classic - Fountain"] = dict(
    base=dict(zoom=1.0, warp=0.4),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0025 + isbeat*0.05;", "q1 = hue;"],
    # everything rises and spreads sideways from the middle, like spray
    pixel=["dy = -0.008 - 0.01*q2;", "dx = (x - 0.5)*(0.02 + 0.03*q2);"],
    waves=[
        dict(smoothing=0.6, per_frame=[f"t1 = q1*6.2832 + {k*1.2};"],
             per_point=[f"x = 0.5 + ({k*2-1})*0.03 + value{k+1}*0.3*(1 - sample*0.5);", "y = 0.02 + sample*0.35;"]
                       + rainbow("t1", "sample*3") + ["a = 1;"])
        for k in range(2)
    ],
    shapes=[
        # droplets falling back down
        dict(sides=10, num_inst=12, rad=0.006, a=1, a2=0.2,
             per_frame=["k = frac(time*0.4 + instance*0.083);",
                        "sd = instance*7.13;",
                        "x = 0.5 + (frac(sd) - 0.5)*0.6*k;",
                        "y = 0.35 + 1.4*k - 1.6*k*k;",
                        "r = 0.5 + 0.5*sin(q1*6.28 + instance); g = 0.5 + 0.5*sin(q1*6.28 + instance + 2.094); b = 0.5 + 0.5*sin(q1*6.28 + instance + 4.189);",
                        "r2 = r; g2 = g; b2 = b; a = 1 - k*0.7;"]),
    ],
    warp=classic_warp(0.955, 0.4),
    comp=classic_comp("lr"),
)

PRESETS["Classic - Spiral Galaxy"] = dict(
    base=dict(zoom=0.99, rot=0.03),
    init=BEAT_INIT + ["spin = 0;"],
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.04;", "spin = spin + 0.02 + 0.05*punch;",
                  "rot = 0.03 + 0.05*punch;", "q1 = hue; q6 = spin;"],
    pixel=["rot = rot*(1.2 - rad);", "zoom = 0.99 - 0.015*rad;"],
    waves=[
        dict(bUseDots=1, samples=512, smoothing=0.4,
             per_frame=[f"t1 = q6 + {k*3.1416}; t2 = q1*6.2832 + {k*2};"],
             per_point=["a2 = sample*9.42 + t1;", "r2 = 0.03 + sample*0.42 + value1*0.05;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t2", "sample*5") + ["a = 1 - sample*0.4;"])
        for k in range(2)
    ],
    warp=classic_warp(0.975, 0.35),
    comp=classic_comp("none"),
)

PRESETS["Classic - Starburst"] = dict(
    base=dict(zoom=1.04),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.003 + isbeat*0.08;", "rot = 0.02*sin(time*0.2);", "q1 = hue;"],
    waves=[
        # spikes: every other point sits on the centre, the rest reach out by loudness
        dict(samples=96, smoothing=0.1, bDrawThick=0, per_frame=["t1 = q1*6.2832;"],
             per_point=["odd = above(sample*48 - floor(sample*48), 0.5);",
                        "a2 = sample*6.2832;", "r2 = odd*(0.03 + min(abs(value1)*0.5, 0.45));",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6") + ["a = 0.7;"]),
    ],
    warp=classic_warp(0.9, 0.25),
    comp=classic_comp("quad"),
)

PRESETS["Classic - Wave Tunnel"] = dict(
    base=dict(zoom=0.94, rot=0.02),
    init=BEAT_INIT + ["spin = 0;"],
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.05;", "spin = spin + 0.006 + 0.03*punch;",
                  "zoom = 0.94;", "rot = 0.02 + 0.03*(treb_att - 1);", "q1 = hue; q6 = spin;"],
    waves=[
        dict(smoothing=0.6, per_frame=[f"t1 = q6 + {k*1.5708}; t2 = q1*6.2832 + {k*1.6};"],
             per_point=SPOKE + rainbow("t2", "sample*2") + ["a = 1;"])
        for k in range(2)
    ],
    warp=classic_warp(0.98, 0.3),
    comp=classic_comp("quad"),
)

PRESETS["Classic - Butterfly"] = dict(
    base=dict(zoom=1.01, warp=0.8),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.05;", "q1 = hue; q6 = time*0.4;"],
    pixel=["rot = 0.03*sin(y*6 + time)*q2;"],
    waves=[
        # left/right channels as x/y, slowly turning (a mono signal still draws a figure)
        dict(samples=512, smoothing=0.5, per_frame=["t1 = q6; t2 = q1*6.2832;"],
             per_point=["u = value1*0.35; w = (value2 + sin(sample*37.7)*value1*0.4)*0.35;",
                        "x = 0.5 + (u*cos(t1) - w*sin(t1));", "y = 0.5 + u*sin(t1) + w*cos(t1);"]
                       + rainbow("t2", "sample*6") + ["a = 1;"]),
    ],
    warp=classic_warp(0.97, 0.45),
    comp=classic_comp("lr"),
)

PRESETS["Classic - Pinwheel"] = dict(
    base=dict(zoom=1.03),
    init=BEAT_INIT + ["spin = 0;"],
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.05;", "spin = spin + 0.025 + 0.08*punch;",
                  "rot = -0.01;", "q1 = hue; q6 = spin;"],
    waves=[
        dict(smoothing=0.7, per_frame=[f"t1 = q6 + {k*1.0472:.4f}; t2 = q1*6.2832 + {k*2.094:.3f};"],
             per_point=SPOKE + rainbow("t2", "sample*3") + ["a = 1;"])
        for k in range(3)
    ],
    warp=classic_warp(0.945, 0.3),
    comp=classic_comp("kal6"),
)

PRESETS["Classic - Ripple Pond"] = dict(
    base=dict(zoom=1.0, fDecay=0.98),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0015 + isbeat*0.07;", "q1 = hue;"],
    # rings of the picture ripple outward on each kick
    pixel=["zoom = 1.01 + 0.04*sin(rad*28 - time*7)*q2;"],
    waves=[
        dict(samples=512, smoothing=0.5, per_frame=["t1 = q1*6.2832;"],
             per_point=["a2 = sample*6.2832;", "r2 = 0.1 + value1*0.08;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6.2832") + ["a = 1;"]),
    ],
    shapes=[
        dict(sides=64, a=0, a2=0, border_a=1, thickOutline=1, num_inst=3,
             per_frame=["k = frac(time*0.6 + instance*0.333);",
                        "rad = 0.08 + 0.5*k;", "border_a = (1 - k)*(0.3 + 0.7*q2);",
                        "border_r = 0.6 + 0.4*sin(q1*6.28 + k*3); border_g = 0.6 + 0.4*sin(q1*6.28 + 2 + k*3); border_b = 0.6 + 0.4*sin(q1*6.28 + 4 + k*3);"]),
    ],
    warp=classic_warp(0.95, 0.35),
    comp=classic_comp("none"),
)

PRESETS["Classic - Neon Helix"] = dict(
    base=dict(zoom=1.0, dx=0.006),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.0025 + isbeat*0.05;", "dx = 0.004 + 0.01*punch;",
                  "q1 = hue; q6 = time*2.5;"],
    waves=[
        dict(bUseDots=k, samples=384, smoothing=0.5,
             per_frame=[f"t1 = q6 + {k*3.1416}; t2 = q1*6.2832 + {k*3};"],
             per_point=["x = sample;",
                        "y = 0.5 + 0.18*sin(sample*12.566 + t1) + value1*0.08;"]
                       + rainbow("t2", "sample*6") + ["a = 0.6 + 0.4*sin(sample*12.566 + t1 + 1.57);"])
        for k in range(2)
    ],
    warp=classic_warp(0.965, 0.35),
    comp=classic_comp("quad"),
)


def classic_react(spec):
    """Louder music, bigger shapes: scale every waveform by the level (q3),
    give the beat a zoom kick, and flash the picture on each kick (q2)."""
    spec["frame"] = spec["frame"] + [
        "amp = 0.45 + 0.55*bass_att + 0.3*mid_att;",
        "zoom = zoom + 0.035*punch;",
        "q2 = punch; q3 = amp;",
    ]
    for w in spec.get("waves", []):
        w["per_point"] = [re.sub(r"value([12])\*", r"value\1*q3*", ln) for ln in w["per_point"]]
    spec["comp"] = spec["comp"].replace("    ret = 1 - exp(", "    ret *= 1 + 0.45*q2;\n    ret = 1 - exp(", 1)


# ---------------------------------------------------------------- layered / parallax
PRESETS["Claude - Parallax Skyline"] = dict(
    ps=3,
    init=BEAT_INIT + ["travel = 0;"],
    frame=BEAT + ["travel = travel + 0.0015 + 0.002*bass_att + 0.006*punch;",
                  "q1 = travel; q2 = punch; q3 = min(bass_att, 2);"],
    warp="""
    ret = 0;
""",
    comp_pre=HASH,
    comp="""
    // six rows of buildings, far to near; each nearer row scrolls faster and sits lower
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float3 col = lerp(float3(0.75, 0.32, 0.30), float3(0.04, 0.02, 0.10), saturate(p.y*1.6 + 0.45));
    float2 mp = p - float2(0.38, 0.27);
    col += float3(1, 0.95, 0.85)*(1 - smoothstep(0.055, 0.06, length(mp))) + float3(0.6, 0.4, 0.5)*0.01/(length(mp) + 0.02);
    col += step(0.997, hash(floor(p*350)))*saturate(p.y*3)*0.7;
    float3 haze = float3(0.45, 0.22, 0.32);
    for (int i = 0; i < 6; i++) {
        float fi = i;
        float near = fi/5;
        col = lerp(col, haze, 0.18);                          // atmosphere between rows
        float x = p.x*(1 + fi*0.12) + q1*(0.3 + fi*0.5) + fi*13.7;
        float w = 0.06 + 0.025*fi;
        float id = floor(x/w);
        float hs = hash(float2(id, fi));
        float top = 0.08 - fi*0.07 + 0.22*hs*hs*(1 - near*0.3);
        float inside = step(p.y, top);
        float3 lc = lerp(float3(0.22, 0.12, 0.26), float3(0.015, 0.01, 0.03), near);
        float bx = frac(x/w);
        float2 g = float2(bx*(5 + fi), (top - p.y)*(70 - fi*6));
        float win = step(0.15, bx)*step(bx, 0.85)*step(0.35, frac(g.x))*step(0.4, frac(g.y))*step(1, g.y);
        float on = step(0.55, hash(floor(g) + id*7.1 + fi));
        float3 wc = lerp(float3(1.0, 0.75, 0.4), float3(0.4, 0.9, 1.0), step(0.75, hash(floor(g) + id)));
        float pulse = 0.6 + 0.4*q3*step(0.85, hash(floor(g) + id*3.3 + floor(time*2)));
        float3 layer = lc + win*on*wc*pulse*(0.25 + 0.75*near);
        float beacon = step(0.7, hs)*(1 - smoothstep(0.004, 0.008, length(float2((bx - 0.5)*w, p.y - top - 0.006))))*step(0.5, frac(time*0.7 + hs*5));
        col = lerp(col, layer, inside) + beacon*float3(1, 0.15, 0.1)*2;
    }
    ret = col;
""",
)

PRESETS["Claude - Layered Ridges"] = dict(
    ps=3,
    init=BEAT_INIT + ["travel = 0;"],
    frame=BEAT + ["travel = travel + 0.001 + 0.0015*bass_att;",
                  "q1 = travel; q2 = time*0.01; q3 = min(bass_att, 2);"],
    warp="""
    ret = 0;
""",
    comp_pre=HASH,
    comp="""
    // misty ridges at seven depths; the sky drifts through sunset, dusk and night colours
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float3 top = 0.5 + 0.5*cos(6.2832*(q2 + float3(0.55, 0.62, 0.72)));
    float3 low = 0.5 + 0.5*cos(6.2832*(q2 + float3(0.0, 0.12, 0.25)));
    float3 col = lerp(low, top*0.35, saturate(p.y*1.8 + 0.4));
    float2 sp = p - float2(-0.2, 0.05);
    col += low*(1 - smoothstep(0.08, 0.085, length(sp)))*1.2 + low*0.02/(length(sp) + 0.03)*(0.6 + 0.3*q3);
    col += step(0.998, hash(floor(p*300)))*saturate(p.y*4)*0.6;
    for (int i = 0; i < 7; i++) {
        float fi = i;
        float near = fi/6;
        float x = p.x + q1*(0.2 + fi*0.6) + fi*7.3;
        float ridge = 0.12 - fi*0.07
            + (0.06 + 0.02*fi)*sin(x*(3 + fi*0.7) + fi)
            + 0.03*sin(x*(9 + fi*2) + fi*2.1)
            + 0.012*sin(x*(23 + fi*3))*(1 + 0.3*q3*near);
        float inside = step(p.y, ridge);
        float3 lc = lerp(lerp(low, top, 0.5)*0.7, float3(0.01, 0.01, 0.02), pow(near, 0.7));
        float3 mist = lerp(low, float3(1, 1, 1), 0.3)*0.5;
        col = lerp(col, mist, 0.25*exp(-abs(p.y - ridge)*12)*(1 - near));   // mist pooled above each ridge
        col = lerp(col, lc, inside);
    }
    ret = col;
""",
)

PRESETS["Claude - Glass Layers"] = dict(
    ps=3,
    base=dict(zoom=1.01, fDecay=0.97),
    init=BEAT_INIT,
    frame=BEAT + ["hue = hue + 0.002 + isbeat*0.05;", "rot = 0.006*sin(time*0.2);",
                  "q1 = hue; q2 = punch; q6 = time*0.15;"],
    waves=[
        dict(samples=512, smoothing=0.5, per_frame=["t1 = q1*6.2832;"],
             per_point=["a2 = sample*6.2832;", "r2 = 0.12 + value1*0.12;",
                        "x = 0.5 + r2*cos(a2);", "y = 0.5 + r2*sin(a2);"]
                       + rainbow("t1", "sample*6.2832") + ["a = 1;"]),
        dict(smoothing=0.6, per_frame=["t1 = q6*3; t2 = q1*6.2832 + 2;"],
             per_point=["s = (sample - 0.5)*0.9; v = value2*0.1;",
                        "x = 0.5 + (s*cos(t1) - v*sin(t1));",
                        "y = 0.5 + s*sin(t1) + v*cos(t1);"] + rainbow("t2", "0") + ["a = 1;"]),
    ],
    warp="""
    ret = lerp(tex2D(sampler_main, uv).xyz, GetBlur1(uv), 0.2)*0.97 - 0.003;
""",
    comp=f"""
    // the same image stacked as six tinted glass sheets at different depths and spins
    float2 p = (uv - 0.5)*aspect.xy;
    float3 col = float3(0.01, 0.01, 0.02);
    for (int i = 5; i >= 0; i--) {{
        float fi = i;
        float sc = 1 + fi*0.45 + 0.1*sin(time*0.3 + fi);
        float an = q6*(fi + 1)*((i % 2 == 0) ? 1 : -1)*0.5;
        float2 q = float2(p.x*cos(an) - p.y*sin(an), p.x*sin(an) + p.y*cos(an))*sc;
        float2 k = q*aspect.zw + 0.5;
        float3 layer = tex2D(sampler_main, k).xyz + GetBlur1(k)*0.6;
        float3 tint = 0.6 + 0.4*cos(6.2832*(q1 + fi*0.13 + float3(0, 0.33, 0.67)));
        float alpha = saturate(dot(layer, {L3})*2.5)*(0.85 - fi*0.1);
        col = lerp(col*0.92, layer*tint*(1.1 - fi*0.12), alpha);
    }}
    ret = 1 - exp(-col*1.6);
""",
)


# ---------------------------------------------------------------- space
SPACE_PRE = HASH + """
float hash3(float3 p) { return hash(float2(dot(p, float3(1, 57, 113)), dot(p, float3(7, 13, 151)))); }
float sph(float3 ro, float3 rd, float3 c, float r)
{
    float3 oc = ro - c;
    float b = dot(oc, rd);
    float h = b*b - dot(oc, oc) + r*r;
    if (h < 0) return -1;
    return -b - sqrt(h);
}
float h33(float3 p)
{
    p = frac(p*0.1031);
    p += dot(p, p.yzx + 33.33);
    return frac((p.x + p.y)*p.z);
}
float3 stars(float3 rd)
{
    // two layers of stars (fine + sparse bright), a dusty galactic band from 3D noise
    float3 col = 0;
    for (int l = 0; l < 2; l++) {
        float sc = l == 0 ? 420 : 160;
        float3 g = rd*sc;
        float3 cell = floor(g);
        float hh = h33(cell + l*17);
        float3 j = float3(h33(cell + 3.1), h33(cell + 5.7), h33(cell + 9.3))*0.6 + 0.2;
        float d = length(frac(g) - j);
        float on = step(l == 0 ? 0.985 : 0.993, hh);
        float br = on*(0.3 + 0.7*h33(cell + 1.7))*saturate(1 - d*(l == 0 ? 2.2 : 1.6));
        float3 tint = lerp(float3(1.0, 0.8, 0.6), float3(0.7, 0.8, 1.0), h33(cell + 2.9));
        col += tint*br*(l == 0 ? 1.2 : 2.5);
    }
    float bandd = abs(dot(rd, normalize(float3(0.25, 1, 0.1))));
    float band = exp(-bandd*bandd*14);
    float n = tex3D(sampler_noisevol_hq, frac(rd*0.45 + 0.1)).x*0.7 + tex3D(sampler_noisevol_hq, frac(rd*1.1 + 0.4)).x*0.3;
    col += band*(float3(0.05, 0.04, 0.07)*(0.4 + n) + float3(0.06, 0.045, 0.03)*smoothstep(0.55, 0.8, n));
    col *= 1 - band*smoothstep(0.55, 0.7, tex3D(sampler_noisevol_hq, frac(rd*0.8 + 0.7)).x)*0.7;
    return col;
}"""

SPACE_CAM = """
    float3 ro = float3(q1, q2, q3);
    float3 fw = normalize(float3(q4, q5, q6));
    float3 rt = normalize(cross(float3(0, 1, 0), fw));
    float3 up = cross(fw, rt);
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float3 rd = normalize(fw*1.2 + rt*p.x + up*p.y);
"""

PRESETS["Claude - Solar System Flythrough"] = dict(
    ps=3,
    init=BEAT_INIT + ["tour = 0.3; sim = 0;"],
    frame=BEAT + [
        # a tour: hold near planet k, then arc over to planet k+1 (1..7, then repeat)
        "sim = sim + 0.002 + 0.002*bass_att; q7 = sim;",
        "tour = tour + 0.0009 + 0.0004*bass_att + 0.002*punch;",
        "kk = floor(tour); f = tour - kk; k1 = kk - 7*floor(kk/7) + 1; k2 = k1 + 1 - 7*above(k1, 6.5);",
        "s = max(0, (f - 0.72)/0.28); s = s*s*(3 - 2*s);",
        "a1 = 2.2*pow(1.5, k1); an1 = sim*6/pow(a1, 1.5) + k1*2.4; p1x = a1*cos(an1); p1z = a1*sin(an1);",
        "a2 = 2.2*pow(1.5, k2); an2 = sim*6/pow(a2, 1.5) + k2*2.4; p2x = a2*cos(an2); p2z = a2*sin(an2);",
        "r1 = if(below(k1, 4.5), 0.12 + 0.05*k1, if(below(k1, 6.5), 0.95 - 0.2*(k1 - 5), 0.45));",
        "r2 = if(below(k2, 4.5), 0.12 + 0.05*k2, if(below(k2, 6.5), 0.95 - 0.2*(k2 - 5), 0.45));",
        "d1 = 5*r1 + 0.6; d2 = 5*r2 + 0.6;",
        "ph1 = an1 + 0.45 + 0.5*f; ph2 = an2 + 0.45;",
        "c1x = p1x + d1*cos(ph1); c1y = d1*0.3 + 0.2*sin(f*6); c1z = p1z + d1*sin(ph1);",
        "c2x = p2x + d2*cos(ph2); c2y = d2*0.3; c2z = p2z + d2*sin(ph2);",
        "camx = c1x + (c2x - c1x)*s; camy = c1y + (c2y - c1y)*s + 3*sin(s*3.14159); camz = c1z + (c2z - c1z)*s;",
        "lk = max(0, min(1, (f - 0.62)/0.3)); lk = lk*lk*(3 - 2*lk);",
        "tx = (p1x + (p2x - p1x)*lk)*0.9; tz = (p1z + (p2z - p1z)*lk)*0.9;",
        "q1 = camx; q2 = camy; q3 = camz; q4 = tx - camx; q5 = -camy*0.85; q6 = tz - camz;",
        "q8 = punch; q9 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=SPACE_PRE + """
float orbitA(float fi) { return 2.2*pow(1.5, fi); }
float3 planetPos(float fi) { float a = orbitA(fi); float an = q7*6/pow(a, 1.5) + fi*2.4; return float3(a*cos(an), 0, a*sin(an)); }
float planetR(float fi) { return (fi < 4.5) ? 0.12 + 0.05*fi : ((fi < 6.5) ? 0.95 - 0.2*(fi - 5) : 0.45); }
float3 moonPos(float fi, float m)
{
    float R = planetR(fi);
    float rm = R*(2.3 + 1.5*m);
    float an = q7*(3.0 - m)*(1.6 - 0.1*fi) + fi*1.7 + m*2.9;
    return planetPos(fi) + float3(rm*cos(an), rm*0.15*sin(an + m), rm*sin(an));
}""",
    comp=SPACE_CAM + """
    // nearest body: 0 = sun, 1..7 = planets
    float tmin = 100000;
    float hit = -1;
    float3 hc = 0;
    float t = sph(ro, rd, float3(0, 0, 0), 1.0);
    if (t > 0) { tmin = t; hit = 0; }
    for (int i = 1; i < 8; i++) {
        float fi = i;
        float3 c = planetPos(fi);
        t = sph(ro, rd, c, planetR(fi));
        if (t > 0 && t < tmin) { tmin = t; hit = fi; hc = c; }
        // moons: one for the inner planets, two for the outer ones
        for (int m = 0; m < 2; m++) {
            float fm = m;
            if (fi < 2.5 && m > 0) continue;
            float3 mc = moonPos(fi, fm);
            float mr = planetR(fi)*(fi > 4.5 ? 0.12 : 0.25);
            t = sph(ro, rd, mc, mr);
            if (t > 0 && t < tmin) { tmin = t; hit = 10 + fi; hc = mc; }
        }
    }
    float3 col = stars(rd);
    // ecliptic plane: faint orbit lines and the rings of planet 5
    float tp = -ro.y/rd.y;
    if (tp > 0 && tp < tmin) {
        float3 pp = ro + rd*tp;
        float rho = length(pp.xz);
        for (int j = 1; j < 8; j++) {
            col += float3(0.2, 0.35, 0.6)*0.35*exp(-abs(rho - orbitA(j))/(0.003*tp + 0.01))*exp(-tp*0.03);
        }
        float3 c5 = planetPos(5);
        float rr = length(pp - c5)/planetR(5);
        float ring = step(1.4, rr)*step(rr, 2.4)*(0.5 + 0.5*sin(rr*40));
        float lit = saturate(dot(normalize(-pp), normalize(c5 - pp)) + 0.6);
        col = lerp(col, float3(0.85, 0.75, 0.55)*lit, ring*0.75);
    }
    if (hit >= 0) {
        float3 hp = ro + rd*tmin;
        if (hit < 0.5) {
            float3 n = normalize(hp);
            float g = tex2D(sampler_noise_hq, n.xz*2 + time*0.01).x;
            col = float3(1.0, 0.7, 0.3)*(1.5 + g + 0.5*q9);
        } else if (hit > 9.5) {
            // moon: grey, cratered
            float3 n = normalize(hp - hc);
            float3 L = normalize(-hp);
            float cr = tex3D(sampler_noisevol_hq, frac(n*0.7 + hit*0.13)).x*0.6 + tex3D(sampler_noisevol_hq, frac(n*2.1 + hit*0.3)).x*0.4;
            col = float3(0.62, 0.6, 0.57)*(0.55 + 0.7*cr)*(0.02 + saturate(dot(n, L)));
        } else {
            float3 n = normalize(hp - hc);
            float3 L = normalize(-hp);
            float dif = saturate(dot(n, L));
            float lon = atan2(n.z, n.x) + q7*0.3;
            float2 tc = float2(lon/6.2832*4, n.y*1.5) + hit*0.37;
            float3 nr = float3(n.x*cos(q7*0.3) - n.z*sin(q7*0.3), n.y, n.x*sin(q7*0.3) + n.z*cos(q7*0.3));
            float nzv = tex3D(sampler_noisevol_hq, frac(nr*0.35 + hit*0.37)).x*0.65 + tex3D(sampler_noisevol_hq, frac(nr*0.9 + hit*0.21)).x*0.35;
            float3 base = 0.5 + 0.45*cos(6.2832*(hit*0.17 + float3(0.0, 0.15, 0.3) + nzv*0.3));
            float giant = step(4.5, hit)*step(hit, 6.5);
            float bands = 0.5 + 0.5*sin(n.y*(9 + hit*2) + nzv*5);
            base = lerp(base, base*(0.6 + 0.6*bands), giant);
            if (abs(hit - 3) < 0.1) {
                base = lerp(float3(0.04, 0.12, 0.4), float3(0.2, 0.4, 0.12), step(0.52, nzv));
                base = lerp(base, float3(1, 1, 1), smoothstep(0.55, 0.75, tex3D(sampler_noisevol_hq, frac(nr*0.6 + 0.5 + time*0.002)).x));
            }
            col = base*(0.03 + dif) + pow(1 - saturate(dot(n, -rd)), 3)*float3(0.3, 0.5, 1)*0.7*dif;
        }
    }
    // sun glow and corona, dimmed when a planet is in front of the sun
    float tb = max(-dot(ro, rd), 0);
    float3 cp = ro + rd*tb;
    float dmin = length(cp);
    float occl = (hit > 0.5 && tmin < tb) ? 0.08 : 1;
    float spikes = 0.7 + 0.3*tex2D(sampler_noise_hq, float2(atan2(dot(cp, up), dot(cp, rt))/6.2832*8, time*0.05)).x;
    col += float3(1.0, 0.6, 0.25)*0.25/(dmin*dmin + 0.02)*spikes*(0.7 + 0.4*q9 + 0.6*q8)*occl;
    ret = 1 - exp(-col*1.3);
""",
)

PRESETS["Claude - Orbital Flythrough"] = dict(
    ps=3,
    init=BEAT_INIT + ["th = 0; sim = 0;"],
    frame=BEAT + [
        # camera swings around the outside of the ring, sometimes diving in close
        "th = th + 0.0009 + 0.0015*bass_att + 0.004*punch;",
        "dive = pow(0.5 + 0.5*sin(th*0.9 - 1), 3);",
        "rc = 34 - 13*dive + 4*sin(th*0.5);",
        "camx = rc*cos(th); camz = rc*sin(th); camy = 9 + 5*sin(th*0.37) - 7*dive;",
        "q1 = camx; q2 = camy; q3 = camz;",
        # look between the star and a point on the ring ahead of us
        "la = th + 0.7 + 0.25*sin(th*0.3);",
        "tx = 20*cos(la)*(0.45 + 0.4*dive); tz = 20*sin(la)*(0.45 + 0.4*dive); ty = -1*dive;",
        "q4 = tx - camx; q5 = ty - camy; q6 = tz - camz;",
        "gth = th + 0.22; grc = rc - 7;",
        "q10 = grc*cos(gth); q11 = camy - 3 + 0.3*sin(time*0.2); q12 = grc*sin(gth);",
        "q13 = -sin(gth); q14 = 0; q15 = cos(gth);",
        "sim = sim + 0.003 + 0.003*bass_att; q7 = sim;",
        "q16 = time*0.05; q8 = punch; q9 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=SPACE_PRE + """
float ell(float3 ro, float3 rd, float3 c, float3 f, float3 s, float3 u, float3 erad)
{
    float3 o = ro - c;
    float3 oo = float3(dot(o, f), dot(o, s), dot(o, u))/erad;
    float3 dd = float3(dot(rd, f), dot(rd, s), dot(rd, u))/erad;
    float a = dot(dd, dd);
    float b = dot(oo, dd);
    float h = b*b - a*(dot(oo, oo) - 1);
    if (h < 0) return -1;
    return (-b - sqrt(h))/a;
}
float glow(float3 ro, float3 rd, float3 pt, float k)
{
    float3 v = pt - ro;
    float along = dot(v, rd);
    float d = length(v - rd*max(along, 0));
    return step(0, along)*k/(d*d + k*0.05);
}
float3 shipPos(float fi) { float R = 9 + 2.5*fi; float an = q7*(1.2 + 0.2*fi) + fi*1.256; return float3(R*cos(an), 1.5*sin(fi*2 + q7*0.3), R*sin(an)); }
float3 shipDir(float fi) { float an = q7*(1.2 + 0.2*fi) + fi*1.256; return float3(-sin(an), 0, cos(an)); }""",
    comp=SPACE_CAM + """
    float tmin = 100000;
    float kind = 0;          // 0 sky, 1 star, 2 gas giant, 3 ring, 4 GSV, 5 small ship
    float3 sc = 0, sf = float3(1, 0, 0), srad = 1;
    // the star
    float t = sph(ro, rd, float3(0, 0, 0), 1.5);
    if (t > 0) { tmin = t; kind = 1; }
    // gas giant outside the ring
    float3 gc = float3(-60, 14, -45);
    t = sph(ro, rd, gc, 13);
    if (t > 0 && t < tmin) { tmin = t; kind = 2; }
    // the Orbital: a ring of radius 20, 2.6 wide
    float Ro = 20, W = 2.2;
    float a = dot(rd.xz, rd.xz), b = dot(ro.xz, rd.xz), c0 = dot(ro.xz, ro.xz) - Ro*Ro;
    float h = b*b - a*c0;
    if (h > 0) {
        float sq = sqrt(h);
        float t1 = (-b - sq)/a, t2 = (-b + sq)/a;
        float tr = -1;
        if (t1 > 0 && abs(ro.y + rd.y*t1) < W) tr = t1;
        else if (t2 > 0 && abs(ro.y + rd.y*t2) < W) tr = t2;
        if (tr > 0 && tr < tmin) { tmin = tr; kind = 3; }
    }
    // the big escort ship (GSV) flying alongside
    float3 gf = normalize(float3(q13, q14, q15));
    float3 gs = normalize(cross(float3(0, 1, 0), gf));
    float3 gu = cross(gf, gs);
    float3 gp = float3(q10, q11, q12);
    t = ell(ro, rd, gp, gf, gs, gu, float3(3.0, 0.3, 0.22));
    if (t > 0 && t < tmin) { tmin = t; kind = 4; sc = gp; sf = gf; srad = float3(3.0, 0.3, 0.22); }
    // small craft overtaking
    for (int i = 0; i < 5; i++) {
        float fi = i;
        float3 c = shipPos(fi);
        float3 f = shipDir(fi);
        float3 s = normalize(cross(float3(0, 1, 0), f));
        t = ell(ro, rd, c, f, s, cross(f, s), float3(0.45, 0.07, 0.05));
        if (t > 0 && t < tmin) { tmin = t; kind = 5; sc = c; sf = f; srad = float3(0.45, 0.07, 0.05); }
    }

    float3 col = stars(rd);
    float3 hp = ro + rd*tmin;
    float3 L = normalize(-hp);
    if (kind == 1) {
        col = float3(1.0, 0.85, 0.6)*(2 + tex2D(sampler_noise_hq, normalize(hp).xz*2 + time*0.01).x);
    } else if (kind == 2) {
        float3 n = normalize(hp - gc);
        float bands = 0.5 + 0.5*sin(n.y*14 + tex3D(sampler_noisevol_hq, frac(n*float3(0.3, 1.2, 0.3) + 0.2)).x*3.5);
        col = lerp(float3(0.55, 0.35, 0.25), float3(0.9, 0.8, 0.65), bands)*(0.02 + saturate(dot(n, L)));
    } else if (kind == 3) {
        float rang = atan2(hp.z, hp.x);
        float3 radial = normalize(float3(hp.x, 0, hp.z));
        float e = abs(hp.y)/W;
        float2 tc = float2((rang - q7*0.05)/6.2832*10, hp.y/W*0.25 + 0.5);
        if (dot(rd, radial) > 0) {
            // inner, habitable face
            float n1 = tex2D(sampler_noise_hq, tc*0.35).x*0.65 + tex2D(sampler_noise_hq, tc*1.1).x*0.35;
            float land = smoothstep(0.5, 0.56, n1);
            float3 ground = lerp(float3(0.03, 0.1, 0.32), lerp(float3(0.18, 0.36, 0.1), float3(0.45, 0.38, 0.25), smoothstep(0.6, 0.7, n1)), land);
            float clouds = smoothstep(0.55, 0.8, tex2D(sampler_noise_hq, tc*0.5 + float2(time*0.004, 0.3)).x*0.7 + tex2D(sampler_noise_hq, tc*1.4).x*0.3);
            float day = smoothstep(-0.75, -0.35, cos(rang - q16));
            col = lerp(ground, float3(1, 1, 1), clouds*0.8)*(0.04 + 1.1*day);
            col += float3(1.0, 0.75, 0.4)*step(0.95, hash(floor(tc*60)))*land*(1 - day)*(1 - clouds)*1.5;
            col = lerp(col, float3(0.45, 0.65, 1.0)*0.35, (1 - exp(-tmin*0.012))*day);
        } else {
            // outer hull: dark panels with blinking lights
            float2 g = frac(tc*float2(8, 4));
            col = float3(0.05, 0.05, 0.06)*(0.6 + 0.4*step(0.08, g.x)*step(0.08, g.y));
            col += float3(1, 0.3, 0.2)*step(0.995, hash(floor(tc*60)))*step(0.7, frac(time*0.7 + hash(floor(tc*60))))*0.6;
        }
        col = lerp(col, float3(0.5, 0.6, 0.7)*(0.2 + 0.8*saturate(dot(-radial, L))), smoothstep(0.92, 0.96, e));
        col += float3(0.3, 0.6, 1.0)*exp(-abs(e - 0.96)*120)*0.8;
    } else if (kind >= 4) {
        float3 s = normalize(cross(float3(0, 1, 0), sf));
        float3 u = cross(sf, s);
        float3 o = hp - sc;
        float3 l = float3(dot(o, sf), dot(o, s), dot(o, u))/srad;
        float3 n = normalize(sf*l.x/srad.x + s*l.y/srad.y + u*l.z/srad.z);
        float dif = saturate(dot(n, L));
        float spec = pow(saturate(dot(rd - 2*dot(rd, n)*n, L)), 30);
        col = float3(0.55, 0.57, 0.62)*(0.05 + dif) + spec*0.8;
        float win = step(0.75, frac(l.x*(kind == 4 ? 60 : 12)))*step(abs(l.z), 0.5)*step(0.4, hash(floor(float2(l.x*(kind == 4 ? 60 : 12), l.y*6))));
        col += float3(1.0, 0.85, 0.6)*win*(kind == 4 ? 0.9 : 0.5);
    }
    // engine glow and short trails (drawn over everything behind them)
    for (int k = 0; k < 5; k++) {
        float fk = k;
        float3 c = shipPos(fk);
        float3 f = shipDir(fk);
        for (int j = 0; j < 4; j++) {
            float3 pt = c - f*(0.47 + j*0.35);
            if (dot(pt - ro, rd) < tmin + 0.5) col += float3(0.4, 0.7, 1.0)*glow(ro, rd, pt, 0.0004*(1 - j*0.22))*(1 + q8);
        }
    }
    for (int j = 0; j < 3; j++) {
        float3 pt = gp - gf*(3.05 + j*0.6) + gu*0.05*(j - 1);
        col += float3(0.5, 0.8, 1.0)*glow(ro, rd, pt, 0.002*(1 - j*0.25))*(1 + 0.5*q9);
    }
    // starlight bloom
    float tb = max(-dot(ro, rd), 0);
    float dmin = length(ro + rd*tb);
    col += float3(1.0, 0.75, 0.45)*0.3/(dmin*dmin + 0.05)*((kind > 1 && tmin < tb) ? 0.1 : 1)*(0.8 + 0.3*q9);
    ret = 1 - exp(-col*1.3);
""",
)


# ---------------------------------------------------------------- driving (pseudo-3D road)
# Each screen row below the horizon is a distance z = camH/(horizon - y); the road's
# centreline at S+z is shifted by the curve relative to the camera's heading at S.
# Walls/rails are found by solving for the distance where the ray reaches their lateral
# offset; cars and lamps are sprites placed at their world distance.
ROAD_HASH = "float hash(float2 p) { float3 p3 = frac(float3(p.x, p.y, p.x)*0.1031); p3 += dot(p3, p3.yzx + 33.33); return frac((p3.x + p3.y)*p3.z); }"
ROAD_COMMON = """
float wallZ(float target, float side, float px, float S, float sl, float yaw, float lane0)
{
    // march out along the ray until it is further than target from the road's
    // centreline, then bisect; robust where a fixed-point solve breaks down
    float z = 1;
    float zp = 1;
    for (int k = 0; k < 48; k++) {
        float w = px*z - (roadX(S + z) - roadX(S) - z*sl + z*yaw) + lane0;
        if (abs(w) > target) {
            float lo = zp, hi = z;
            for (int j = 0; j < 6; j++) {
                float zm = 0.5*(lo + hi);
                float wm = px*zm - (roadX(S + zm) - roadX(S) - zm*sl + zm*yaw) + lane0;
                if (abs(wm) > target) hi = zm; else lo = zm;
            }
            return hi;
        }
        zp = z;
        z = z*1.12 + 0.2;
    }
    return -1;
}
float3 lightDot(float2 p, float2 lp, float r) { return r*r/(dot(p - lp, p - lp) + r*r); }"""

PRESETS["Claude - Tokyo Expressway"] = dict(
    ps=3,
    init=BEAT_INIT + ["S = 0; cur = 1; lanepos = -5.25;"],
    frame=BEAT + [
        "S = S + 0.9 + 0.6*bass_att + 2*punch;",
        # which of our three lanes have a car within -8..40 m (same positions as the shader's traffic)
        "free0 = 1; free1 = 1; free2 = 1;",
    ] + ['zc = (0*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free0 = free0*(1 - above(zc, -8)*below(zc, 40));', 'zc = (1*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free1 = free1*(1 - above(zc, -8)*below(zc, 40));', 'zc = (2*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free2 = free2*(1 - above(zc, -8)*below(zc, 40));', 'zc = (3*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free0 = free0*(1 - above(zc, -8)*below(zc, 40));', 'zc = (4*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free1 = free1*(1 - above(zc, -8)*below(zc, 40));', 'zc = (5*61.3 + 25*time - S)/360; zc = (zc - floor(zc))*360 - 30; free2 = free2*(1 - above(zc, -8)*below(zc, 40));'] + [
        "freecur = if(equal(cur, 0), free0, if(equal(cur, 1), free1, free2));",
        "want = if(freecur, if(isbeat*below(rand(100), 30), cur + if(below(rand(100), 50), -1, 1), cur), cur + if(equal(cur, 0), 1, if(equal(cur, 2), -1, if(below(rand(100), 50), -1, 1))));",
        "want = min(max(want, 0), 2);",
        "freewant = if(equal(want, 0), free0, if(equal(want, 1), free1, free2));",
        "want = if(freewant + equal(cur, 1)*0, want, if(equal(cur, 1), 2 - want, cur));",
        "freewant = if(equal(want, 0), free0, if(equal(want, 1), free1, free2));",
        "cur = if(freewant, want, cur);",
        "tgt = -1.75 - 3.5*cur;",
        "lanepos = lanepos + (tgt - lanepos)*0.06;",
        "cv = -6*0.000169*sin(S*0.013) - 3*0.000961*sin(S*0.031 + 1);",
        "q1 = S; q2 = lanepos; q3 = 0.02*sin(time*0.11); q4 = cv*40 + (tgt - lanepos)*0.03; q8 = punch;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=ROAD_HASH + """
float roadX(float s) { return 6*sin(s*0.013) + 3*sin(s*0.031 + 1); }
float roadDX(float s) { return 0.078*cos(s*0.013) + 0.093*cos(s*0.031 + 1); }
float roadY(float s) { return 7*sin(s*0.009) + 3.5*sin(s*0.021 + 2); }
float roadDY(float s) { return 0.063*cos(s*0.009) + 0.0735*cos(s*0.021 + 2); }
float pool(float s) { float d = abs(frac(s/30 + 0.5) - 0.5)*30; return exp(-d*d/60); }
float yrel(float z, float S, float sly) { return roadY(S + z) - roadY(S) - z*sly; }
float rayH(float z, float py, float S, float sly) { return 1.3 + py*z - yrel(z, S, sly); }""" + ROAD_COMMON,
    comp="""
    // night drive on an elevated Tokyo-style expressway over hills; traffic keeps left
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float roll = q4;
    p = float2(p.x*cos(roll) - p.y*sin(roll), p.x*sin(roll) + p.y*cos(roll));
    float S = q1, lane0 = q2, yaw = q3;
    float camH = 1.3, hy = 0.04, py = p.y - hy;
    float sl = roadDX(S), sly = roadDY(S);
    float head = atan(sl) + yaw;
    float3 haze = float3(0.22, 0.09, 0.2);
    float3 col = lerp(haze, float3(0.02, 0.02, 0.07), saturate(py*2.5));
    // distant skyline in three rows, with neon signs
    for (int i = 2; i >= 0; i--) {
        float fi = i;
        float x = p.x + head*(1.2 - fi*0.3) + fi*7.7;
        float w = 0.035 + 0.015*(2 - fi);
        float id = floor(x/w);
        float hs = hash(float2(id, fi));
        float top = hy + 0.03 + (0.32 - fi*0.08)*hs*hs;
        float bx = frac(x/w);
        float2 g = float2(bx*6, (top - p.y)*90);
        float win = step(0.3, frac(g.x))*step(0.4, frac(g.y))*step(0.5, hash(floor(g) + id*3.1 + fi));
        float3 bc = float3(0.03, 0.025, 0.05)*(1 + fi*0.5) + win*lerp(float3(1, 0.8, 0.5), float3(0.6, 0.9, 1), step(0.7, hash(floor(g) + id)))*0.6;
        float neon = step(0.7, hs)*step(abs(bx - 0.5), 0.3)*step(abs(p.y - (top - 0.03)), 0.012);
        bc = lerp(bc, (0.5 + 0.5*cos(6.2832*(hs*5 + float3(0, 0.33, 0.67))))*1.5, neon);
        col = lerp(col, bc, step(p.y, top));
        col = lerp(col, haze, 0.15);
    }
    // march along the ray to find where it meets the (hilly) road surface
    float zg = 100000;
    float z = 0.5;
    for (int m = 0; m < 56; m++) {
        float zn = z*1.09 + 0.3;
        if (rayH(zn, py, S, sly) < 0) {
            float lo = z, hi = zn;
            for (int j = 0; j < 5; j++) { float zm = 0.5*(lo + hi); if (rayH(zm, py, S, sly) < 0) hi = zm; else lo = zm; }
            zg = hi;
            break;
        }
        z = zn;
        if (z > 600) break;
    }
    float zref = min(zg, 60);
    float wxr = p.x*zref - (roadX(S + zref) - roadX(S) - zref*sl + zref*yaw) + lane0;
    float side = (wxr > 0) ? 1 : -1;
    float wx = wxr;
    float zs = 100000;
    // overpasses every 260 m
    float zo = 260*(1 - frac(S/260));
    if (zo < 4) zo += 260;
    float yo = rayH(zo, py, S, sly);
    float zw = wallZ(11.2, side, p.x, S, sl, yaw, lane0);
    float hw = rayH(zw, py, S, sly);
    float zb = wallZ(17, side, p.x, S, sl, yaw, lane0);
    float hb = rayH(zb, py, S, sly);
    float sb = S + zb;
    float blk = floor(sb/25);
    float Hb = 10 + 45*pow(hash(float2(blk, side)), 1.5);
    float alley = step(0.92, frac(sb/25));
    if (yo > 5.2 && yo < 6.6 && zo < zg) {
        zs = zo;
        col = float3(0.05, 0.05, 0.06) + float3(1, 0.7, 0.4)*0.6*step(yo, 5.35)*step(0.5, frac(p.x*zo*0.5));
        col = lerp(col, haze, 1 - exp(-zo*0.004));
    } else if (zg < 99999 && abs(wx) <= 11.2) {
        float s = S + zg;
        zs = zg;
        float lit = pool(s);
        float aw = abs(wx);
        float dash = step(0.5, frac(s/12));
        col = (0.04 + 0.03*tex2D(sampler_noise_hq, float2(wx*0.3, s*0.05)).x)*(0.5 + 1.5*lit)*float3(1, 0.85, 0.7);
        float lines = ((1 - smoothstep(0.07, 0.12, abs(aw - 3.6))) + (1 - smoothstep(0.07, 0.12, abs(aw - 7.2))))*dash + (1 - smoothstep(0.07, 0.12, abs(aw - 10.6)));
        col += lines*float3(0.8, 0.8, 0.75)*(0.25 + 0.75*lit);
        col = lerp(col, float3(0.2, 0.2, 0.22)*(0.5 + lit), step(aw, 0.45));
        col += float3(1, 0.55, 0.2)*0.08*lit;
        col = lerp(col, haze, 1 - exp(-zg*0.004));
    } else if (zw > 0 && zw < zg && hw < 1.1) {
        zs = zw;
        float sw = S + zw;
        col = float3(0.09, 0.09, 0.1)*(0.6 + 0.8*pool(sw)) + float3(1, 0.6, 0.2)*step(abs(hw - 0.8), 0.04)*step(0.7, frac(sw/4))*0.8;
        col = lerp(col, haze, 1 - exp(-zw*0.004));
    } else if (zb > 0 && hb < Hb && hb > -40 && alley < 0.5) {
        // buildings lining the expressway: windows, vertical neon signs, billboards
        zs = zb;
        float2 g = float2(sb/1.6, hb/3.2);
        float win = step(0.25, frac(g.x))*step(0.3, frac(g.y))*step(0.45, hash(floor(g) + blk*7.1 + side));
        float3 wc = lerp(float3(1.0, 0.8, 0.55), float3(0.55, 0.85, 1.0), step(0.7, hash(floor(g) + blk)));
        col = float3(0.03, 0.03, 0.045) + win*wc*0.55;
        float3 nc = 0.5 + 0.5*cos(6.2832*(hash(float2(blk, 5)) + float3(0, 0.33, 0.67)));
        float fb = frac(sb/25);
        float sign1 = step(0.03, fb)*step(fb, 0.07)*step(4, hb)*step(hb, Hb - 4)*step(0.3, frac(hb/2.2));
        col = lerp(col, nc*1.8*(0.8 + 0.2*sin(time*12 + blk)), sign1);
        float board = step(0.25, fb)*step(fb, 0.7)*step(Hb - 11, hb)*step(hb, Hb - 3)*step(0.55, hash(float2(blk, side + 9)));
        col = lerp(col, lerp(nc, nc.zxy, saturate((hb - Hb + 11)/8))*(1.2 + 0.2*sin(hb*20)), board);
        col = lerp(col, haze, 1 - exp(-zb*0.004));
    } else if (py < 0) {
        // the city far below, seen past the barrier
        float zl = min(zg, 400);
        col = float3(0.02, 0.015, 0.03) + float3(1, 0.75, 0.45)*step(0.96, hash(floor(float2(p.x*zl, zl)*0.4)))*0.7;
        col = lerp(col, haze, 1 - exp(-zl*0.006));
    }
    // sodium lamps over the median
    for (int k = 0; k < 12; k++) {
        float sk = (floor(S/30) + 1 + k)*30;
        float zk = sk - S;
        if (zk < zs) {
            float rk = roadX(sk) - roadX(S) - zk*sl + zk*yaw;
            col += float3(1.0, 0.6, 0.25)*lightDot(p, float2((rk - lane0)/zk, hy + (7.5 - camH + yrel(zk, S, sly))/zk), 0.4/zk)*0.9*exp(-zk*0.004);
        }
    }
    // traffic: 0-5 our direction in our three lanes (we weave past), 6-9 oncoming
    float zbest = zs;
    for (int c = 0; c < 10; c++) {
        float fc = c;
        float onc = step(5.5, fc);
        float m3 = fc - 3*floor(fc/3);
        float lanes = (onc > 0) ? 1.75 + 3.5*m3 : -1.75 - 3.5*m3;
        float zc = (onc > 0) ? frac((fc*97.1 - 25*time - S)/360)*360 - 30 : frac((fc*61.3 + 25*time - S)/360)*360 - 30;
        if (zc > 2 && zc < zbest) {
            float sc = S + zc;
            float rc = roadX(sc) - roadX(S) - zc*sl + zc*yaw;
            float yr = yrel(zc, S, sly);
            float cx0 = (lanes + rc - lane0)/zc;
            if (abs(p.x - cx0) < 0.9/zc && p.y > hy + (yr - camH)/zc && p.y < hy + (yr + 1.35 - camH)/zc) {
                zbest = zc;
                float3 body = 0.5 + 0.45*cos(6.2832*(hash(float2(fc, 9)) + float3(0, 0.33, 0.67)));
                col = lerp(body*0.06*(1 + pool(sc)*3), haze, 1 - exp(-zc*0.004));
            }
            float3 lc = (onc > 0) ? float3(1, 0.95, 0.85) : float3(1, 0.08, 0.05);
            float ly = hy + (yr + 0.8 - camH)/zc;
            float r = ((onc > 0) ? 0.25 : 0.12)/zc;
            float bright = (onc > 0) ? 1 : 1 + 1.5*q8;
            col += lc*bright*(lightDot(p, float2(cx0 - 0.65/zc, ly), r) + lightDot(p, float2(cx0 + 0.65/zc, ly), r))*0.6*exp(-zc*0.005);
        }
    }
    ret = 1 - exp(-col*1.6);
""",
)

PRESETS["Claude - Touge Night Run"] = dict(
    ps=3,
    init=BEAT_INIT + ["S = 0;"],
    frame=BEAT + [
        "S = S + 0.55 + 0.45*bass_att + 1.5*punch;",
        "cv = -22*0.000121*sin(S*0.011) - 10*0.000729*sin(S*0.027 + 1) - 4*0.003969*sin(S*0.063 + 2);",
        "q1 = S; q2 = -1.6 + 0.3*sin(time*0.5); q3 = cv*8; q4 = cv*6;",
        "q5 = 18 + 7*sin(time*0.21) - 5*punch; q6 = 0.6*sin(time*0.6); q7 = 600 - frac(time/30)*2100; q8 = punch;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=ROAD_HASH + """
float roadX(float s) { return 22*sin(s*0.011) + 10*sin(s*0.027 + 1) + 4*sin(s*0.063 + 2); }
float roadDX(float s) { return 0.242*cos(s*0.011) + 0.27*cos(s*0.027 + 1) + 0.252*cos(s*0.063 + 2); }""" + ROAD_COMMON,
    comp="""
    // downhill mountain pass at night: only headlights, guardrails and a rival to chase
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float roll = q4;
    p = float2(p.x*cos(roll) - p.y*sin(roll), p.x*sin(roll) + p.y*cos(roll));
    float S = q1, lane0 = q2, yaw = q3;
    float camH = 1.15, hy = 0.08, dz = hy - p.y;
    float sl = roadDX(S);
    float head = atan(sl) + yaw;
    float zr = q5, xr = lane0 + q6, zon = q7;
    // sky: stars and far ridges
    float3 col = lerp(float3(0.04, 0.05, 0.1), float3(0.0, 0.0, 0.02), saturate((p.y - hy)*3));
    col += step(0.997, hash(floor((p + float2(head, 0))*300)))*0.6*saturate((p.y - hy)*8);
    float rx = p.x + head*0.9;
    float ridge = hy + 0.05 + 0.04*sin(rx*5 + 1) + 0.02*sin(rx*13 + 2) + 0.008*sin(rx*37);
    col = lerp(col, float3(0.01, 0.012, 0.02), step(p.y, ridge));
    float zs = 100000;
    float zg = (dz > 0) ? camH/dz : 100000;
    float side;
    if (dz > 0) {
        float rel0 = roadX(S + zg) - roadX(S) - zg*sl + zg*yaw;
        side = (p.x*zg - rel0 + lane0 > 0) ? 1 : -1;
    } else {
        float rel0 = roadX(S + 80) - roadX(S) - 80*sl + 80*yaw;
        side = (p.x*80 - rel0 + lane0 > 0) ? 1 : -1;
    }
    // tree walls either side, tall enough to rise above the horizon
    float zt = wallZ(7.5, side, p.x, S, sl, yaw, lane0);
    float ht = camH - dz*zt;
    float st = S + zt;
    float treeH = 8 + 6*tex2D(sampler_noise_hq, float2(st*0.004, side*0.3 + 0.5)).x + 2*tex2D(sampler_noise_hq, float2(st*0.03, side*0.3)).x;
    if (zt > 0 && zt < zg && ht > 0 && ht < treeH) {
        zs = zt;
        float leaf = tex2D(sampler_noise_hq, float2(st*0.15, ht*0.2)).x;
        float beam = exp(-zt*0.05)*0.5 + exp(-abs(zt - zr - 14)*0.1)*0.3*step(zr, zt);
        col = float3(0.01, 0.025, 0.015)*(0.4 + leaf) + float3(0.25, 0.35, 0.2)*beam*leaf*0.4;
    } else if (dz > 0) {
        float z = zg;
        float s = S + z;
        float rel = roadX(s) - roadX(S) - z*sl + z*yaw;
        float wx = p.x*z - rel + lane0;
        float zw = wallZ(3.9, side, p.x, S, sl, yaw, lane0);
        float hw = camH - dz*zw;
        // headlight beams: ours, the rival's (ahead of it) and the oncoming car's
        float myBeam = exp(-z*0.03)*exp(-pow((wx - lane0)/(1.5 + z*0.18), 2));
        float rBeam = step(zr, z)*exp(-pow((z - zr - 14)/16, 2))*exp(-pow((wx - xr)/2.5, 2));
        float oBeam = step(2, zon)*step(z, zon)*exp(-pow((zon - z - 14)/16, 2))*exp(-pow((wx - 1.6)/2.5, 2));
        float light = 0.05 + 1.3*myBeam + 0.9*rBeam + 1.2*oBeam;
        if (abs(wx) > 3.9 && zw > 0 && zw < z && hw < 0.8) {
            // guardrail: rail band, posts, orange reflectors
            zs = zw;
            float sw = S + zw;
            float lw = 0.05 + 1.3*exp(-zw*0.03)*0.6;
            float rail = step(0.45, hw);
            float post = step(frac(sw/2.5), 0.08);
            col = float3(0.5, 0.52, 0.55)*lw*max(rail, post*0.6) + float3(1, 0.5, 0.1)*step(abs(hw - 0.6), 0.05)*step(frac(sw/10), 0.04)*(0.5 + 2*lw);
        } else if (abs(wx) > 3.9) {
            zs = z;
            col = float3(0.015, 0.02, 0.012)*light*(0.5 + tex2D(sampler_noise_hq, float2(wx*0.2, s*0.1)).x);
        } else {
            zs = z;
            float aw = abs(wx);
            col = float3(0.12, 0.12, 0.13)*(0.6 + 0.6*tex2D(sampler_noise_hq, float2(wx*0.4, s*0.08)).x)*light;
            float yel = (1 - smoothstep(0.04, 0.07, abs(aw - 0.12)));
            float edge = (1 - smoothstep(0.06, 0.1, abs(aw - 3.25)));
            col += float3(1, 0.75, 0.1)*yel*(0.1 + light) + float3(0.9, 0.9, 0.85)*edge*(0.05 + 0.8*light);
        }
    }
    // the rival: body, tail lights (brake on the beat), headlight spill
    if (zr > 2 && zr < zs) {
        float sc = S + zr;
        float rc = roadX(sc) - roadX(S) - zr*sl + zr*yaw;
        float cx0 = (xr + rc - lane0)/zr;
        if (abs(p.x - cx0) < 0.85/zr && p.y > hy - camH/zr && p.y < hy - (camH - 1.25)/zr) {
            col = float3(0.85, 0.86, 0.9)*(0.08 + 0.5*exp(-zr*0.03));
        }
        float ly = hy - (camH - 0.75)/zr;
        float r = 0.12/zr;
        col += float3(1, 0.06, 0.03)*(1 + 2*q8)*(lightDot(p, float2(cx0 - 0.6/zr, ly), r) + lightDot(p, float2(cx0 + 0.6/zr, ly), r))*0.7;
    }
    // occasional oncoming car: blinding headlights in the other lane
    if (zon > 2 && zon < zs + 5) {
        float sc = S + zon;
        float rc = roadX(sc) - roadX(S) - zon*sl + zon*yaw;
        float cx0 = (1.6 + rc - lane0)/zon;
        float ly = hy - (camH - 0.7)/zon;
        float r = 0.35/zon;
        col += float3(1, 0.97, 0.9)*(lightDot(p, float2(cx0 - 0.6/zon, ly), r) + lightDot(p, float2(cx0 + 0.6/zon, ly), r))*1.2;
    }
    ret = 1 - exp(-col*1.8);
""",
)


# Tokyo Expressway, rebuilt as a real 3D scene (ray-marched SDF): an elevated
# deck on pillars, separate tower blocks with setbacks either side, overpasses,
# median lamps and traffic as solid cars. The whole world follows the road's
# curve (and its hills, unless HILLS = 0), so nothing "unrolls" in the distance.
TOKYO_PRE = H21 + LOOKAT + """
float HILLS = 1.0;
float roadX(float z) { return 6*sin(z*0.013) + 3*sin(z*0.031 + 1); }
float roadY(float z) { return HILLS*(5*sin(z*0.009) + 2.5*sin(z*0.021 + 2)); }
float bx(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
float3 toLocal(float3 p) { return float3(p.x - roadX(p.z), p.y - roadY(p.z), p.z); }
float carZ(float c, float S, float T)
{
    float onc = step(5.5, c);
    float k = onc > 0.5 ? (c*97.1 - 25*T - S)/360 : (c*61.3 + 25*T - S)/360;
    return S + (k - floor(k))*360 - 30;
}
float carX(float c)
{
    float m3 = c - 3*floor(c/3);
    return step(5.5, c) > 0.5 ? 1.75 + 3.5*m3 : -1.75 - 3.5*m3;
}
float bTop(float2 c) { float r = h21(c + 3.1); return h21(c + 12.4) < 0.22 ? -10 : 2 + 48*r*r*r + 6*h21(c + 7.7); }
float2 bHalf(float2 c) { return float2(4.5 + 3*h21(c + 1.7), 4.5 + 3*h21(c + 5.3)); }
float buildings(float3 q)
{
    float2 c = floor(q.xz/20);
    float2 lp = q.xz - c*20 - 10;
    float d = 1000;
    if (abs(c.x*20 + 10) > 20 && bTop(c) > -5) {
        float2 hw = bHalf(c);
        float top = bTop(c);
        d = bx(float3(lp.x, q.y - (top - 14)*0.5, lp.y), float3(hw.x, (top + 14)*0.5, hw.y));
        // a narrower upper tier on the tall ones
        if (top > 30) d = min(d, bx(float3(lp.x, q.y - top - 6, lp.y), float3(hw.x*0.6, 6, hw.y*0.6)));
    }
    float2 wall = 10 - abs(lp);
    return min(d, min(wall.x, wall.y) + 0.4);
}
float deck(float3 q)
{
    float d = max(abs(q.x) - 11.8, abs(q.y + 0.5) - 0.5);
    d = min(d, max(abs(abs(q.x) - 11.6) - 0.2, abs(q.y - 0.55) - 0.55));
    d = min(d, max(abs(q.x) - 0.25, abs(q.y - 0.4) - 0.4));
    float zl = q.z - 40*floor(q.z/40 + 0.5);
    d = min(d, max(length(float2(q.x*0.5, zl)) - 1.3, abs(q.y + 7.5) - 6.5));
    // overpass every 260 m
    float zo = q.z - 260*floor(q.z/260 + 0.5);
    d = min(d, max(abs(zo) - 5, abs(q.y - 7.4) - 0.7));
    d = min(d, max(abs(zo) - 5.2, abs(q.y - 8.4) - 0.3)*1 + step(abs(q.x), 200)*0);
    return d;
}
float cars(float3 q, float S, float T)
{
    float d = 1000;
    for (int i = 0; i < 10; i++) {
        float fc = i;
        float cz = carZ(fc, S, T);
        float3 cp = float3(q.x - carX(fc), q.y - 0.75, q.z - cz);
        d = min(d, bx(cp, float3(0.9, 0.6, 2.2)) - 0.08);
        d = min(d, bx(cp - float3(0, 0.75, 0.3), float3(0.75, 0.3, 1.1)) - 0.05);
    }
    return d;
}
float sceneT(float3 p, float S, float T)
{
    float3 q = toLocal(p);
    return min(min(min(q.y + 14, buildings(q)), deck(q)), cars(q, S, T));
}
float3 neonC(float k) { return 0.55 + 0.45*cos(6.2832*(k + float3(0, 0.33, 0.67))); }
"""

PRESETS["Claude - Tokyo Expressway"]["comp_pre"] = TOKYO_PRE
PRESETS["Claude - Tokyo Expressway"]["frame"] = PRESETS["Claude - Tokyo Expressway"]["frame"][:-1] + [
    "q1 = S; q2 = lanepos; q4 = (tgt - lanepos)*0.03; q8 = punch; q9 = time;",
]
PRESETS["Claude - Tokyo Expressway"]["comp"] = """
    // night drive on a Tokyo expressway: elevated deck, towers either side,
    // overpasses, sodium lamps, traffic keeping left; we weave between lanes
    """ + SCREEN + """
    float S = q1, T = q9;
    float3 ro = float3(roadX(S) + q2, roadY(S) + 1.3, S);
    float zt = S + 24;
    float3 ta = float3(roadX(zt) + q2*0.8, roadY(zt) + 1.1, zt);
    float3 rd = camRay(ro, ta, q4, p, 1.15);
    float t = 0.2;
    float hit = 0;
    for (int i = 0; i < 180; i++) {
        float d = sceneT(ro + rd*t, S, T);
        if (d < min(0.0015*t + 0.002, 0.08)) { hit = 1; break; }
        t += d*0.85;
        if (t > 420) break;
    }
    float3 haze = float3(0.2, 0.08, 0.2);
    float3 col = lerp(haze, float3(0.02, 0.02, 0.06), saturate(rd.y*3));
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
        float3 q = toLocal(pos);
        float2 e = float2(0.005 + 0.0005*t, 0);
        float3 n = normalize(float3(sceneT(pos + e.xyy, S, T) - sceneT(pos - e.xyy, S, T), sceneT(pos + e.yxy, S, T) - sceneT(pos - e.yxy, S, T), sceneT(pos + e.yyx, S, T) - sceneT(pos - e.yyx, S, T)));
        float lampPool = exp(-pow(q.z - 30*floor(q.z/30 + 0.5), 2)/90);
        float dB = buildings(q), dD = deck(q), dC = cars(q, S, T);
        if (dC < 0.05 && dC <= dD) {
            // car bodies: glossy paint catching the lamps
            float ci = 0;
            float best = 1000;
            for (int i = 0; i < 10; i++) { float fc = i; float dz = abs(q.z - carZ(fc, S, T)) + abs(q.x - carX(fc)); if (dz < best) { best = dz; ci = fc; } }
            float3 body = 0.5 + 0.45*cos(6.2832*(h21(float2(ci, 9)) + float3(0, 0.33, 0.67)));
            col = body*(0.05 + 0.4*lampPool*saturate(n.y)) + float3(1, 0.7, 0.4)*pow(saturate(n.y), 8)*0.3;
        } else if (dD < 0.05 && dD <= dB) {
            if (n.y > 0.7 && q.y > -0.1 && q.y < 0.1 && abs(q.x) < 11.4) {
                // road surface: asphalt, lane lines, sodium light pools, wet sheen
                float aw = abs(q.x);
                float dash = step(0.5, frac(q.z/12));
                float lines = ((1 - smoothstep(0.07, 0.12, abs(aw - 3.5))) + (1 - smoothstep(0.07, 0.12, abs(aw - 7.0))))*dash + (1 - smoothstep(0.07, 0.12, abs(aw - 10.6)));
                col = float3(0.05, 0.045, 0.045)*(0.6 + 1.6*lampPool) + lines*float3(0.85, 0.85, 0.8)*(0.25 + 0.75*lampPool);
                col += float3(1, 0.55, 0.2)*0.12*lampPool;
            } else {
                // concrete: barriers, pillars, overpasses
                col = float3(0.12, 0.12, 0.13)*(0.4 + 0.6*saturate(dot(n, normalize(float3(0.3, 1, -0.4)))))*(0.6 + 0.8*lampPool);
                col += float3(1, 0.6, 0.2)*step(abs(q.y - 0.9), 0.04)*step(0.75, frac(q.z/4))*0.7;
            }
        } else if (q.y < -13.9) {
            // street level far below: dark, dotted with lights
            col = float3(0.02, 0.015, 0.03) + float3(1, 0.75, 0.45)*step(0.97, h21(floor(q.xz*0.5)))*0.8;
        } else {
            // towers: lit window grid, neon sign strips, red rooftop beacons
            float2 c = floor(q.xz/20);
            float a = abs(n.x) > 0.5 ? q.z : q.x;
            float2 g = float2(a/1.6, q.y/3.2);
            float on = step(0.55 - 0.25*h21(c + 4.4), h21(floor(g) + c*13.1));
            float win = step(0.25, frac(g.x))*step(0.3, frac(g.y))*on*step(abs(n.y), 0.5);
            float3 wc = lerp(float3(1.0, 0.82, 0.55), float3(0.6, 0.85, 1.0), step(0.7, h21(floor(g) + 2.2)));
            // far away the window grid averages out instead of shimmering
            float near = saturate(1.6 - t/90);
            col = float3(0.03, 0.03, 0.045)*(0.6 + 0.4*saturate(n.y + 0.5)) + lerp(float3(0.9, 0.75, 0.6)*0.13*step(abs(n.y), 0.5), win*wc*0.6, near);
            float k = h21(c + 8.8);
            float facing = step(0.5, -sign(q.x)*n.x);
            float2 lp = q.xz - c*20 - 10;
            float sAlong = abs(n.x) > 0.5 ? lp.y : lp.x;
            float sign1 = facing*step(0.45, k)*step(abs(sAlong - (k - 0.5)*6), 0.7)*step(4, q.y)*step(q.y, bTop(c) - 16)*step(0.3, frac(q.y/2.4));
            col = lerp(col, neonC(k*7)*1.8*(0.85 + 0.15*sin(T*9 + k*40)), sign1);
            float board = facing*step(0.7, k)*step(abs(q.y - (bTop(c) - 18)), 4)*step(abs(sAlong), 3.5);
            col = lerp(col, lerp(neonC(k*3), neonC(k*3 + 0.4), saturate((q.y - bTop(c) + 22)/8))*1.3, board);
        }
        col = lerp(col, haze, 1 - exp(-t*0.008));
    }
    // sodium lamps over the median, and the traffic's lights (only where visible)
    for (int k = 0; k < 14; k++) {
        float lz = (floor(S/30) + 1 + k)*30;
        float3 lp = float3(roadX(lz), roadY(lz) + 8, lz);
        float3 v = lp - ro;
        float tl = dot(v, rd);
        if (tl > 0 && (hit < 0.5 || tl < t + 1)) {
            float dl = length(v - rd*tl);
            float w = 0.25 + tl*0.004;
            col += float3(1.0, 0.6, 0.25)*w*w/(dl*dl + w*w*0.2)*0.12*exp(-tl*0.006);
        }
    }
    for (int i = 0; i < 10; i++) {
        float fc = i;
        float cz = carZ(fc, S, T);
        if (cz > S + 2) {
            float onc = step(5.5, fc);
            float3 base = float3(roadX(cz) + carX(fc), roadY(cz) + 0.85, cz - (onc > 0.5 ? -2.3 : 2.3));
            float3 lc = onc > 0.5 ? float3(1, 0.95, 0.85) : float3(1, 0.06, 0.04)*(1 + 1.5*q8);
            for (int s = -1; s < 2; s += 2) {
                float3 v = base + float3(0.65*s, 0, 0) - ro;
                float tl = dot(v, rd);
                if (tl > 0 && (hit < 0.5 || tl < t + 0.5)) {
                    float dl = length(v - rd*tl);
                    float rr = onc > 0.5 ? 0.25 : 0.12;
                    col += lc*rr*rr/(dl*dl + rr*rr*0.15)*0.05*exp(-tl*0.004);
                }
            }
        }
    }
    ret = 1 - exp(-col*1.6);
"""

# Flat versions: Tokyo without the hills, Touge without the banking and with gentler bends.
import copy as _copy
_t = _copy.deepcopy(PRESETS["Claude - Tokyo Expressway"])
_t["comp_pre"] = _t["comp_pre"].replace("float HILLS = 1.0;", "float HILLS = 0.0;")
PRESETS["Claude - Tokyo Expressway Flat"] = _t
_g = _copy.deepcopy(PRESETS["Claude - Touge Night Run"])
_g["frame"] = [ln.replace("q4 = cv*6;", "q4 = 0;").replace("cv = -22*", "cv = 0.6*(-22*").replace("*sin(S*0.063 + 2);", "*sin(S*0.063 + 2));") if ln.startswith(("cv =", "q1 =")) else ln for ln in _g["frame"]]
_g["comp_pre"] = (_g["comp_pre"]
    .replace("return 22*sin(s*0.011) + 10*sin(s*0.027 + 1) + 4*sin(s*0.063 + 2);", "return 0.6*(22*sin(s*0.011) + 10*sin(s*0.027 + 1) + 4*sin(s*0.063 + 2));")
    .replace("return 0.242*cos(s*0.011) + 0.27*cos(s*0.027 + 1) + 0.252*cos(s*0.063 + 2);", "return 0.6*(0.242*cos(s*0.011) + 0.27*cos(s*0.027 + 1) + 0.252*cos(s*0.063 + 2));"))
PRESETS["Claude - Touge Night Run Flat"] = _g


# ---------------------------------------------------------------- terrain fly-through (ray marched)
VNOISE = HASH + """
float vnoise(float2 p)
{
    float2 i = floor(p);
    float2 f = frac(p);
    f = f*f*(3 - 2*f);
    float a = hash(i), b = hash(i + float2(1, 0)), c = hash(i + float2(0, 1)), d = hash(i + float2(1, 1));
    return lerp(lerp(a, b, f.x), lerp(c, d, f.x), f.y);
}"""

PRESETS["Claude - Mountain Valley Flight"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0;"],
    frame=BEAT + [
        "fz = fz + 0.12 + 0.1*bass_att + 0.3*punch;",
        "q1 = fz; q2 = punch; q3 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=VNOISE + """
float pathX(float z) { return 14*sin(z*0.018) + 6*sin(z*0.043 + 1); }
float terrain(float2 p, int oct)
{
    float h = 0;
    float amp = 1;
    float2 q = p*0.06;
    for (int i = 0; i < 6; i++) {
        if (i >= oct) break;
        float n = 1 - abs(vnoise(q)*2 - 1);
        h += n*n*amp;
        amp *= 0.5;
        q = q*2.03 + float2(1.7, 9.2);
    }
    float vx = abs(p.x - pathX(p.y));
    return h*16*(0.06 + 0.94*smoothstep(3.0, 26.0, vx));
}""",
    comp="""
    // fly along a winding valley; ridges rise on both sides, peaks appear as it bends
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float fz = q1;
    float3 ro = float3(pathX(fz), 0, fz);
    float3 ah = float3(pathX(fz + 6), 0, fz + 6);
    ro.y = 3.2 + 0.8*sin(time*0.23) + terrain(ro.xz, 3)*0.4;
    float3 fw = normalize(float3(ah.x - ro.x, 0.25, ah.z - ro.z));
    float3 rt = normalize(cross(float3(0, 1, 0), fw));
    float3 up = cross(fw, rt);
    float bank = (pathX(fz + 12) - 2*pathX(fz + 6) + pathX(fz))*0.08;
    p = float2(p.x*cos(bank) - p.y*sin(bank), p.x*sin(bank) + p.y*cos(bank));
    float3 rd = normalize(fw*1.1 + rt*p.x + up*p.y);
    float3 sun = normalize(float3(-0.7, 0.3, 0.65));
    float sd = saturate(dot(rd, sun));
    float3 sky = lerp(float3(1.0, 0.62, 0.4), float3(0.25, 0.4, 0.75), saturate(rd.y*2.5));
    sky += float3(1, 0.8, 0.5)*(pow(sd, 400)*4 + pow(sd, 8)*0.3*(1 + 0.5*q3));
    float t = 0.2;
    float hit = 0;
    float tl = t;
    for (int i = 0; i < 100; i++) {
        float3 pos = ro + rd*t;
        float d = pos.y - terrain(pos.xz, 4);
        if (d < 0) { hit = 1; break; }
        tl = t;
        t += max(d*0.4, 0.01*t + 0.02);
        if (t > 260) break;
    }
    if (hit > 0) {
        // refine the crossing between the last point above and the first below
        for (int j = 0; j < 6; j++) {
            float tm = 0.5*(tl + t);
            float3 pm = ro + rd*tm;
            if (pm.y - terrain(pm.xz, 4) < 0) t = tm; else tl = tm;
        }
    }
    float3 col = sky;
    if (hit > 0) {
        float3 pos = ro + rd*t;
        float e = 0.03 + 0.002*t;
        float h0 = terrain(pos.xz, 4);
        float3 n = normalize(float3(terrain(pos.xz - float2(e, 0), 5) - terrain(pos.xz + float2(e, 0), 5), 2*e, terrain(pos.xz - float2(0, e), 5) - terrain(pos.xz + float2(0, e), 5)));
        // soft shadow toward the sun
        float sh = 1;
        float ts = 0.3;
        for (int k = 0; k < 18; k++) {
            float3 sp = pos + sun*ts;
            float dd = sp.y - terrain(sp.xz, 3);
            sh = min(sh, saturate(8*dd/ts));
            ts += max(dd*0.5, 0.4);
            if (sh < 0.01 || ts > 60) break;
        }
        float dif = saturate(dot(n, sun))*sh;
        float slope = n.y;
        float3 grass = float3(0.18, 0.28, 0.09), rock = float3(0.32, 0.27, 0.24), snow = float3(1, 0.98, 0.96);
        float3 alb = lerp(rock, grass, smoothstep(0.7, 0.85, slope)*(1 - smoothstep(5, 8, h0)));
        alb = lerp(alb, snow, smoothstep(7.5, 9, h0 + slope*2)*smoothstep(0.5, 0.7, slope));
        float water = 1 - smoothstep(0.25, 0.35, h0);
        alb = lerp(alb, float3(0.1, 0.2, 0.3), water);
        col = alb*(0.08 + 1.5*dif*float3(1, 0.82, 0.62)) + alb*float3(0.25, 0.35, 0.55)*0.35*slope;
        col += water*float3(1, 0.7, 0.45)*pow(saturate(dot(rd - 2*dot(rd, n)*n, sun)), 20);
        float3 haze = lerp(float3(0.55, 0.62, 0.8), float3(1.0, 0.7, 0.5), pow(sd, 3));
        col = lerp(col, haze, 1 - exp(-t*0.011));
    }
    ret = 1 - exp(-col*1.4);
""",
)

# ---------------------------------------------------------------- future megacity (ray-marched SDF)
FUTURE_PRE = """
float h21(float2 p) { float3 q = frac(float3(p.xyx)*0.1031); q += dot(q, q.yzx + 33.33); return frac((q.x + q.y)*q.z); }
float box(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
// towers from the ground (up to y = top) and from the ceiling (down to y = bot)
float midCell(float2 c) { return step(-1.5, c.x)*step(c.x, 0.5); }
float topOf(float2 c) { float r = h21(c + 3.7); return lerp(-4 + 15*r*r, -3.6 - 5*r, midCell(c)); }
float botOf(float2 c) { float r = h21(c + 9.1); return lerp(4 - 14*r*r, 3.4 + 5*r, midCell(c)); }
float2 hwOf(float2 c) { return 1.0 + 0.55*float2(h21(c), h21(c + 1.3)); }
float bridgeY(float bz) { return h21(float2(bz, 4.4)) > 0.5 ? 2.5 : -2.3; }
float sceneD(float3 p)
{
    float2 c = floor(p.xz/4);
    float2 lp = p.xz - c*4 - 2;
    float2 hw = hwOf(c);
    float top = topOf(c), bot = botOf(c);
    float d = box(float3(lp.x, p.y - (top - 40)*0.5, lp.y), float3(hw.x, (top + 40)*0.5, hw.y));
    d = min(d, box(float3(lp.x, p.y - (bot + 40)*0.5, lp.y), float3(hw.x*0.85, (40 - bot)*0.5, hw.y*0.85)));
    // floating mid-level blocks beside the corridor
    if (h21(c + 5.5) > 0.55 && midCell(c) < 0.5) {
        float my = -0.5 + 5*(h21(c + 6.6) - 0.5);
        d = min(d, box(float3(lp.x, p.y - my, lp.y), float3(hw.x*0.7, 0.9, hw.y*0.7)));
    }
    // never step past the cell wall: neighbours may hold something closer
    float2 wall = 2 - abs(lp);
    d = min(d, min(wall.x, wall.y) + 0.06);
    // sky-bridges spanning the corridor every 14 units (most of them)
    float bz = floor(p.z/14);
    float lz = p.z - bz*14 - 7;
    if (h21(float2(bz, 2.2)) > 0.25) {
        float by = bridgeY(bz);
        d = min(d, box(float3(p.x, p.y - by, lz), float3(9, 0.14, 0.55)));
        d = min(d, box(float3(p.x, p.y - by - 0.45, lz), float3(9, 0.03, 0.03)));
    }
    return d;
}
float3 neon(float k) { return k < 0.33 ? float3(0.1, 0.9, 1.0) : (k < 0.66 ? float3(1.0, 0.15, 0.7) : float3(1.0, 0.6, 0.15)); }
"""

PRESETS["Claude - Future City Flythrough"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0;"],
    frame=BEAT + [
        "fz = fz + 0.09 + 0.06*bass_att + 0.25*punch;",
        "camx = 1.4*sin(fz*0.031); camy = 0.9*sin(fz*0.023 + 1);",
        "q1 = camx; q2 = camy; q3 = fz;",
        "q4 = 1.4*0.031*cos(fz*0.031)*3; q5 = 0.9*0.023*cos(fz*0.023 + 1)*3; q6 = -q4*0.6;",
        "q7 = punch; q8 = min(bass_att, 2); q9 = time;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=FUTURE_PRE,
    comp="""
    // a canyon of megastructures: towers rise from the depths and hang from above,
    // bridges cross the corridor, flying traffic streams along the lanes
    float2 p = float2((uv.x - 0.5)*texsize.x/texsize.y, 0.5 - uv.y);
    float rl = q6;
    p = float2(p.x*cos(rl) - p.y*sin(rl), p.x*sin(rl) + p.y*cos(rl));
    float3 ro = float3(q1, q2, q3);
    float3 fw = normalize(float3(q4, q5 + 0.02, 1));
    float3 rt = normalize(cross(float3(0, 1, 0), fw));
    float3 up = cross(fw, rt);
    float3 rd = normalize(fw*1.0 + rt*p.x + up*p.y);
    float t = 0.05;
    float hit = 0;
    for (int i = 0; i < 110; i++) {
        float d = sceneD(ro + rd*t);
        if (d < 0.002*t + 0.001) { hit = 1; break; }
        t += d;
        if (t > 140) break;
    }
    float3 fogc = float3(0.10, 0.05, 0.16) + float3(0.05, 0.12, 0.2)*saturate(rd.y*2) + float3(0.25, 0.08, 0.15)*saturate(-rd.y*2);
    float3 col = fogc;
    if (hit > 0) {
        float3 pos = ro + rd*t;
        float2 e = float2(0.004, 0);
        float3 n = normalize(float3(sceneD(pos + e.xyy) - sceneD(pos - e.xyy), sceneD(pos + e.yxy) - sceneD(pos - e.yxy), sceneD(pos + e.yyx) - sceneD(pos - e.yyx)));
        float2 c = floor(pos.xz/4);
        float k = h21(c + 11.1);
        float3 nc = neon(k);
        float top = topOf(c), bot = botOf(c);
        float bz = floor(pos.z/14);
        float isBridge = step(abs(pos.y - bridgeY(bz)), 0.6)*step(abs(pos.z - bz*14 - 7), 0.6)*step(0.25, h21(float2(bz, 2.2)));
        // facade: grid of windows, some lit
        float a = abs(n.x) > 0.5 ? pos.z : pos.x;
        float2 wc = float2(a*4, pos.y*5);
        float wl = step(0.4, frac(wc.x))*step(0.45, frac(wc.y));
        float on = step(0.78 - 0.1*step(0.5, h21(c + 21.7)), h21(floor(wc) + c*17));
        float3 wcol = lerp(float3(1.0, 0.8, 0.55), nc, step(0.7, h21(floor(wc) + 3.3)));
        col = float3(0.03, 0.035, 0.05)*(0.4 + 0.6*abs(n.y)) + wcol*wl*on*step(abs(n.y), 0.5)*0.7;
        // neon trim along tower tops/bottoms and vertical edges
        float trim = exp(-abs(pos.y - top)*14) + exp(-abs(pos.y - bot)*14);
        float2 lp = pos.xz - c*4 - 2;
        float2 hw = hwOf(c);
        float hws = pos.y > 0 ? 0.85 : 1.0;
        float ed = abs(n.x) > 0.5 ? abs(abs(lp.y) - hw.y*hws) : abs(abs(lp.x) - hw.x*hws);
        float edge = exp(-ed*30)*step(0.6, k);
        col += nc*(trim*1.4 + edge*0.6*(0.6 + 0.4*sin(pos.y*3 + q9*4)))*(1 + q7)*step(abs(n.y), 0.5);
        // bridges: dark decks with a glowing underside strip
        col = lerp(col, float3(0.04, 0.04, 0.06) + neon(h21(float2(bz, 9.9)))*exp(-abs(pos.y - bridgeY(bz) + 0.14)*25)*2*(0.8 + 0.4*q8), isBridge);
        col = lerp(col, fogc, 1 - exp(-t*0.045));
    }
    // flying traffic: four lanes of light parallel to the corridor
    for (int l = 0; l < 4; l++) {
        float fl = l;
        float odd = fl - 2*floor(fl*0.5);
        float dir = fl < 1.5 ? -1.0 : 1.0;
        float2 lane = float2(2.6*dir, lerp(-1.3, 1.6, odd));
        float tl = dot(lane - ro.xy, rd.xy)/max(dot(rd.xy, rd.xy), 0.0001);
        float3 cp = ro + rd*max(tl, 0);
        float dl = length(cp.xy - lane);
        float zz = cp.z - dir*q9*(14 + 3*fl);
        float car = pow(saturate(0.5 + 0.5*sin(zz*0.35 + fl*1.7)), 40)*step(0.5, h21(float2(floor(zz*0.35/6.2832), fl)));
        float vis = step(0, tl)*step(tl, hit > 0 ? t : 140.0);
        float3 lc = dir < 0 ? float3(1.0, 0.95, 0.85) : float3(1.0, 0.15, 0.1);
        col += lc*car*vis*0.0025/(dl*dl + 0.0004)*exp(-tl*0.02);
    }
    ret = 1 - exp(-col*1.5);
""",
)


def slug(name):
    name = name.replace("Claude - ", "").replace("Classic - ", "classic-")
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# ---------------------------------------------------------------- fractals, Bryce, cathedral, black hole
PRESETS["Claude - Mandelbrot Dive"] = dict(
    ps=3,
    init=BEAT_INIT + ["zd = 0; tg = 0; hp = 0;"],
    frame=BEAT + [
        # dive deeper (faster on bass and kicks); at the float precision limit start
        # over on the next target
        "zd = zd + 0.0045 + 0.004*bass_att + 0.025*punch;",
        "tg = if(above(zd, 7.6), tg + 1, tg);",
        "tg = tg - 5*floor(tg/5);",
        "zd = if(above(zd, 7.6), 0, zd);",
        "hp = hp + 0.001 + 0.004*treb_att + 0.03*punch;",
        "q1 = zd; q2 = tg; q3 = punch; q4 = hp; q5 = time*0.05;",
    ],
    warp="""
    ret = 0;
""",
    comp="""
    // escape-time Mandelbrot, zooming into one of five famous spots
    """ + SCREEN + """
    float2 ctr = float2(-0.743643887, 0.131825904);
    if (q2 > 0.5) ctr = float2(-0.7746806106, 0.1374168856);
    if (q2 > 1.5) ctr = float2(-1.2507670, 0.0201240);
    if (q2 > 2.5) ctr = float2(-0.1607013, 1.0375665);
    if (q2 > 3.5) ctr = float2(0.2549870, 0.0005);
    p *= 1 - 0.12*q3*exp(-dot(p, p)*6);
    float sc = 2.6*exp(-q1);
    float a = q5;
    float2 c = ctr + sc*float2(p.x*cos(a) - p.y*sin(a), p.x*sin(a) + p.y*cos(a));
    float2 z = float2(0, 0);
    float n = 0;
    float esc = 0;
    for (int i = 0; i < 320; i++) {
        z = float2(z.x*z.x - z.y*z.y, 2*z.x*z.y) + c;
        if (dot(z, z) > 256) { esc = 1; break; }
        n += 1;
    }
    float sn = n - log2(log2(dot(z, z))) + 4;
    float3 col = 0.5 + 0.5*cos(6.2832*(sn*0.018 + q4 + float3(0.0, 0.15, 0.3)));
    col *= 0.35 + 0.65*saturate(sn*0.05);
    col = esc > 0.5 ? col : float3(0.0, 0.0, 0.0);
    float fade = smoothstep(0, 0.35, q1)*smoothstep(7.6, 7.2, q1);
    ret = col*fade*(1 + 0.5*q3);
""",
)

PRESETS["Claude - Julia Morph"] = dict(
    ps=3,
    init=BEAT_INIT + ["ja = 0; hp = 0;"],
    frame=BEAT + [
        "ja = ja + 0.003 + 0.004*mid_att + 0.03*punch;",
        "hp = hp + 0.002 + 0.03*punch;",
        "q1 = ja; q2 = 0.7885 + 0.012*(bass_att - 1); q3 = punch; q4 = hp; q5 = time*0.07;",
    ],
    warp="""
    ret = 0;
""",
    comp="""
    // Julia set whose constant circles the Mandelbrot boundary with the music
    """ + SCREEN + """
    float a = q5;
    float zm = 1.45 - 0.15*q3;
    float2 z = zm*float2(p.x*cos(a) - p.y*sin(a), p.x*sin(a) + p.y*cos(a));
    float2 c = q2*float2(cos(q1), sin(q1));
    float n = 0;
    float trap = 10;
    for (int i = 0; i < 200; i++) {
        z = float2(z.x*z.x - z.y*z.y, 2*z.x*z.y) + c;
        trap = min(trap, abs(z.y));
        if (dot(z, z) > 256) break;
        n += 1;
    }
    float sn = n - log2(log2(max(dot(z, z), 1.0001))) + 4;
    float3 col = 0.5 + 0.5*cos(6.2832*(sn*0.03 + q4 + float3(0.0, 0.1, 0.25)));
    col *= saturate(sn*0.06);
    col += float3(1.0, 0.8, 0.5)*exp(-trap*30)*0.6;
    ret = col*(1 + 0.5*q3);
""",
)

BRYCE_PRE = H21 + LOOKAT + """
float vn(float2 x)
{
    float2 i = floor(x);
    float2 f = frac(x);
    f = f*f*(3 - 2*f);
    return lerp(lerp(h21(i), h21(i + float2(1, 0)), f.x), lerp(h21(i + float2(0, 1)), h21(i + float2(1, 1)), f.x), f.y);
}
float mtn(float2 xz)
{
    // fractal ridges that rise away from the valley the camera flies along
    float h = 0;
    float a = 0.5;
    float2 q = xz*0.025;
    for (int i = 0; i < 5; i++) { h += a*(1 - abs(vn(q)*2 - 1)); q = q*2.03 + 7.1; a *= 0.5; }
    return h*h*34*smoothstep(28, 70, abs(xz.x));
}
float3 sph(float k, float bounce)
{
    // sphere k: centre xyz and radius; one every 16 units along the valley
    float side = h21(float2(k, 1)) > 0.5 ? 1 : -1;
    float r = 1.6 + 2.2*h21(float2(k, 2));
    float x = side*(4 + 10*h21(float2(k, 3)));
    return float3(x, r + 0.3 + bounce*h21(float2(k, 4))*2.5, k*16);
}
float sphR(float k) { return 1.6 + 2.2*h21(float2(k, 2)); }
float hitSph(float3 ro, float3 rd, float3 c, float r)
{
    float3 oc = ro - c;
    float b = dot(oc, rd);
    float h = b*b - dot(oc, oc) + r*r;
    if (h < 0) return -1;
    return -b - sqrt(h);
}
float3 skyCol(float3 rd, float3 sun)
{
    float3 col = lerp(float3(0.75, 0.82, 0.9), float3(0.12, 0.3, 0.7), saturate(rd.y*1.6));
    col += float3(1.0, 0.8, 0.5)*pow(saturate(dot(rd, sun)), 300)*3 + float3(1.0, 0.6, 0.3)*pow(saturate(dot(rd, sun)), 8)*0.25;
    // cloud layer
    if (rd.y > 0) {
        float2 cp = rd.xz/rd.y*2;
        float cl = vn(cp*0.6 + 3.3)*0.6 + vn(cp*1.4)*0.3 + vn(cp*3.1)*0.1;
        col = lerp(col, float3(1.0, 0.97, 0.95), smoothstep(0.5, 0.8, cl)*saturate(rd.y*4)*0.9);
    }
    return col;
}
"""

PRESETS["Claude - Bryce World"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0;"],
    frame=BEAT + [
        "fz = fz + 0.06 + 0.05*bass_att + 0.2*punch;",
        "q1 = fz; q2 = 4*sin(fz*0.02); q3 = punch; q4 = min(bass_att, 2); q5 = time;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=BRYCE_PRE,
    comp="""
    // surreal 90s 3D render: chrome spheres over a glossy checker plain, fractal
    // mountains, a big sky; the spheres bounce with the bass
    """ + SCREEN + """
    float3 ro = float3(q2, 3.2 + 0.8*sin(q1*0.05), q1);
    float3 ta = float3(4*sin((q1 + 12)*0.02), 3.5, q1 + 12);
    float3 rd = camRay(ro, ta, -0.04*cos(q1*0.02), p, 1.2);
    float3 sun = normalize(float3(-0.6, 0.35, 0.7));
    float bounce = 0.3*q4 + 0.6*q3;
    float3 col = float3(0, 0, 0);
    float refl = 1;
    for (int b = 0; b < 2; b++) {
        float tBest = 1000;
        float kind = 0;
        float3 sc = float3(0, 0, 0);
        float sr = 1;
        // spheres near the ray's path
        float k0 = floor(ro.z/16);
        for (int s = -1; s < 7; s++) {
            float k = k0 + s;
            float3 c = sph(k, bounce);
            float r = sphR(k);
            float th = hitSph(ro, rd, c, r);
            if (th > 0.001 && th < tBest) { tBest = th; kind = 1; sc = c; sr = r; }
        }
        // ground plane
        if (rd.y < 0) { float tg = -ro.y/rd.y; if (tg < tBest) { tBest = tg; kind = 2; } }
        // mountains (only rays that can reach them)
        if (abs(rd.x) > 0.05 && rd.y < 0.35) {
            float t = 20;
            for (int m = 0; m < 70; m++) {
                float3 pp = ro + rd*t;
                float mh = mtn(pp.xz);
                float dh = pp.y - mh;
                if (dh < 0.01*t && mh > 0.2) { if (t < tBest) { tBest = t; kind = 3; } break; }
                t += max(dh*0.45, 0.06*t);
                if (t > 400) break;
            }
        }
        float3 c = skyCol(rd, sun);
        float3 pos = ro + rd*tBest;
        float3 n = float3(0, 1, 0);
        float mirror = 0;
        if (kind > 0.5 && kind < 1.5) {
            n = normalize(pos - sc);
            c = float3(0.02, 0.02, 0.03) + float3(1, 0.9, 0.7)*pow(saturate(dot(reflect(rd, n), sun)), 60)*2;
            mirror = 0.9;
        } else if (kind > 1.5 && kind < 2.5) {
            float ch = step(0.5, frac(pos.x*0.125))*1 + step(0.5, frac(pos.z*0.125));
            ch = ch - 2*floor(ch*0.5);
            float3 base = lerp(float3(0.85, 0.82, 0.75), float3(0.08, 0.1, 0.25), ch);
            // sphere shadows on the floor
            float sh = 1;
            float k0s = floor(pos.z/16);
            for (int s = -1; s < 2; s++) {
                float k = k0s + s;
                if (hitSph(pos + n*0.01, sun, sph(k, bounce), sphR(k)) > 0) sh = 0.35;
            }
            c = base*(0.3 + 0.7*sh*saturate(dot(n, sun)));
            mirror = 0.35;
        } else if (kind > 2.5) {
            float2 e = float2(0.3, 0);
            n = normalize(float3(mtn(pos.xz - e.xy) - mtn(pos.xz + e.xy), 2*e.x, mtn(pos.xz - e.yx) - mtn(pos.xz + e.yx)));
            float3 rock = lerp(float3(0.55, 0.35, 0.25), float3(0.75, 0.6, 0.45), vn(pos.xz*0.3));
            rock = lerp(rock, float3(0.95, 0.95, 1.0), smoothstep(16, 22, pos.y + 4*vn(pos.xz*0.1))*smoothstep(0.5, 0.8, n.y));
            c = rock*(0.25 + 0.85*saturate(dot(n, sun)));
        }
        if (kind > 0.5) c = lerp(c, float3(0.75, 0.82, 0.9), 1 - exp(-tBest*0.004));
        col += refl*(1 - mirror)*c;
        refl *= mirror;
        if (mirror < 0.01) break;
        ro = pos + n*0.01;
        rd = reflect(rd, n);
    }
    ret = 1 - exp(-col*1.3*(1 + 0.25*q3));
""",
)

CATHEDRAL_PRE = H21 + LOOKAT + """
// gothic nave along z: clustered pillars every 4 units at x = +-4, pointed arcade
// arches, a pointed rib vault (apex ~16), aisles to x = +-8 with stained glass
float cath(float3 p)
{
    float ax = abs(p.x);
    float zl = p.z - 4*floor(p.z/4 + 0.5);
    float zc = 2 - abs(zl);
    float d = p.y;
    d = min(d, 8 - ax);
    d = min(d, max(9 - p.y, 4.3 - ax));
    // nave vault: solid above y = 10 outside the pointed arch
    float L = length(float2(ax + 3, p.y - 10));
    d = min(d, max(L - 7, 10 - p.y));
    // wall above the arcade, pierced by pointed arches between the pillars
    float L2 = length(float2(abs(zl) + 1, p.y - 6));
    d = min(d, max(abs(ax - 4) - 0.35, max(L2 - 3, 6 - p.y)));
    // clustered pillars
    float2 cp = float2(ax - 4, zc);
    float pil = length(cp) - 0.42;
    pil = min(pil, length(cp - float2(0.42, 0)) - 0.17);
    pil = min(pil, length(cp + float2(0.42, 0)) - 0.17);
    pil = min(pil, length(cp - float2(0, 0.42)) - 0.17);
    pil = min(pil, max(length(cp) - 0.62, p.y - 0.6));
    d = min(d, pil);
    // transverse ribs over the nave, springing from the pillars
    d = min(d, max(length(float2(L - 7, zc)) - 0.2, 9.6 - p.y));
    // diagonal ribs crossing each bay
    float dg = abs(abs(p.x) - abs(zl)*2);
    d = min(d, max(length(float2(L - 7, dg*0.45)) - 0.16, 9.6 - p.y));
    return d;
}
float3 glass(float2 w)
{
    // stained glass: leaded cells in deep colours
    float2 cell = floor(w*float2(5, 4));
    float k = h21(cell + 17);
    float3 c = k < 0.3 ? float3(0.1, 0.25, 1.0) : (k < 0.55 ? float3(0.9, 0.08, 0.1) : (k < 0.75 ? float3(1.0, 0.7, 0.1) : (k < 0.9 ? float3(0.1, 0.8, 0.3) : float3(0.6, 0.2, 0.9))));
    float2 f = frac(w*float2(5, 4));
    float lead = smoothstep(0.0, 0.08, min(min(f.x, 1 - f.x), min(f.y, 1 - f.y)));
    return c*lead;
}
float win(float z, float y)
{
    // pointed lancet windows centred in each bay of the outer walls
    float zl = z - 4*floor(z/4 + 0.5);
    float body = step(abs(zl), 1.0)*step(2.0, y)*step(y, 6.5);
    float top = step(6.5, y)*step(length(float2(abs(zl) + 1.0, y - 6.5)), 2.0);
    return max(body, top);
}
"""

PRESETS["Claude - Gothic Cathedral"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0;"],
    frame=BEAT + [
        "fz = fz + 0.035 + 0.03*bass_att + 0.12*punch;",
        "look = pow(0.5 + 0.5*sin(time*0.09), 3);",
        "q1 = fz; q2 = 1.6*sin(fz*0.05); q3 = punch; q4 = min(bass_att, 2); q5 = look; q6 = time;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=CATHEDRAL_PRE,
    comp="""
    // flying down the nave of a gothic cathedral; the stained glass and the light
    // shafts through it swell with the music
    """ + SCREEN + """
    float3 ro = float3(q2, 3.2 + 1.2*q5, q1);
    float3 ta = ro + float3(-q2*0.3 + 0.8*sin(q6*0.13), 0.6 + 7*q5, 6);
    float3 rd = camRay(ro, ta, 0.05*sin(q6*0.11), p, 1.0);
    float t = 0.1;
    float hit = 0;
    for (int i = 0; i < 120; i++) {
        float d = cath(ro + rd*t);
        if (d < 0.002*t) { hit = 1; break; }
        t += d*0.9;
        if (t > 90) break;
    }
    float glow = 0.8 + 0.5*q4 + 0.8*q3;
    float3 L = normalize(float3(1, 0.55, 0.25));
    float3 col = float3(0.02, 0.015, 0.03);
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
        float2 e = float2(0.01, 0);
        float3 n = normalize(float3(cath(pos + e.xyy) - cath(pos - e.xyy), cath(pos + e.yxy) - cath(pos - e.yxy), cath(pos + e.yyx) - cath(pos - e.yyx)));
        float ao = saturate(cath(pos + n*0.4)/0.4)*0.5 + saturate(cath(pos + n*1.2)/1.2)*0.5;
        float3 stone = float3(0.55, 0.48, 0.38)*(0.75 + 0.25*h21(floor(pos.yz*float2(2, 1)) + floor(pos.x)));
        // light: warm candle glow low down, coloured light from the windows
        float side = pos.x > 0 ? 1 : -1;
        float3 wl = lerp(float3(0.8, 0.75, 0.7), 0.5 + 0.5*cos(6.2832*(floor(pos.z/4 + 0.5)*0.13 + float3(0.6, 0.0, 0.3))), 0.15);
        float3 light = float3(1.0, 0.6, 0.3)*0.35*exp(-pos.y*0.25) + wl*0.55*saturate(dot(n, float3(-side, 0.3, 0)) + 0.3)*glow + float3(0.25, 0.22, 0.3)*saturate(n.y*-1 + 0.2)*glow*0.6;
        col = stone*light*(0.25 + 0.75*ao);
        if (abs(abs(pos.x) - 8) < 0.02 && win(pos.z, pos.y) > 0.5)
            col = glass(float2(pos.z*0.5 + 0.5, pos.y*0.45))*glow*1.3;
        // floor: dark polished slabs reflecting a little
        if (pos.y < 0.01) col = lerp(col, float3(0.05, 0.045, 0.05)*(0.6 + 0.4*step(0.5, frac(pos.x*0.5)*0.5 + frac(pos.z*0.5)*0.5)), 0.5);
        col = lerp(col, float3(0.06, 0.05, 0.09), 1 - exp(-t*0.03));
    }
    // light shafts: sample the ray, see if sunlight through a window reaches the point
    float tm = min(t, 40);
    float3 shaft = float3(0, 0, 0);
    for (int s = 0; s < 24; s++) {
        float ts = tm*(s + 0.5 + 0.4*(h21(floor(uv*texsize.xy*0.5)) - 0.5))/24;
        float3 sp = ro + rd*ts;
        float k = (8 - sp.x)/L.x;
        float3 wp = sp + L*k;
        float w = win(wp.z, wp.y)*step(0, k);
        shaft += w*(0.5 + 0.5*cos(6.2832*(floor(wp.z/4 + 0.5)*0.13 + float3(0.6, 0.0, 0.3))))*exp(-ts*0.04);
    }
    col += shaft*(tm/24)*0.05*glow;
    ret = 1 - exp(-col*2.2);
""",
)

PRESETS["Claude - Black Hole Infall"] = dict(
    ps=3,
    init=BEAT_INIT + ["orb = 0; dip = 0;"],
    frame=BEAT + [
        # orbit with the gas (faster on bass/kicks); dip slowly swings the camera
        # down through the disk and up again
        "orb = orb + 0.0035 + 0.002*bass_att + 0.012*punch;",
        "dip = dip + 0.0011 + 0.0006*bass_att;",
        "q1 = orb; q2 = dip; q3 = punch; q4 = time; q5 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=H21 + LOOKAT + """
float3 blackbody(float t)
{
    // t ~ 0..1.5: dull red -> orange -> white -> blue-white
    return saturate(float3(1.6*t, 1.6*t*t, 1.2*t*t*t) + float3(0, 0, 0.15*t));
}
float3 stars(float3 d)
{
    float3 a = abs(d);
    float2 sp = a.x > a.y ? (a.x > a.z ? d.yz/a.x : d.xy/a.z) : (a.y > a.z ? d.xz/a.y : d.xy/a.z);
    float2 g = sp*120;
    float2 c = floor(g);
    float k = h21(c + floor(d.x*3) + floor(d.y*3)*7 + floor(d.z*3)*13);
    float2 o = float2(h21(c + 5.1), h21(c + 9.3)) - frac(g);
    float s = step(0.92, k)*exp(-dot(o, o)*60)*(k - 0.9)*12;
    float band = exp(-abs(d.y + 0.25*d.x)*6);
    return float3(0.9, 0.9, 1.0)*s + float3(0.25, 0.2, 0.3)*band*0.25;
}
""",
    comp="""
    // orbiting a black hole inside its accretion disk: the camera rides along with
    // the gas, sinks into the glowing disk, passes through it and rises out the
    // other side; light still bends around the hole
    """ + SCREEN + """
    float an = q1;
    float rc = 10.5 + 4*cos(q2*0.7);
    float sw2 = sin(q2*2);
    float cy = 5*sign(sw2)*pow(abs(sw2), 1.4);
    float3 ro = float3(rc*cos(an), cy, rc*sin(an));
    float3 tg = float3(-sin(an), 0, cos(an));
    float3 ta = ro + tg*1.6 - normalize(float3(ro.x, 0, ro.z))*3.2 - float3(0, cy*0.35, 0);
    float3 rd = camRay(ro, ta, 0.15*sin(q4*0.07) - 0.12, p, 1.0);
    float3 pos = ro;
    float3 v = rd;
    float3 hv = cross(pos, v);
    float h2 = dot(hv, hv);
    float3 col = float3(0, 0, 0);
    float trans = 1;
    float esc = 0;
    for (int i = 0; i < 240; i++) {
        float r = length(pos);
        float rr = length(pos.xz);
        float H = 0.035*rr + 0.03;
        float inDisk = step(abs(pos.y), 3*H)*step(2.4, rr)*step(rr, 17);
        float dt = clamp(0.06*r, 0.03, 1.5);
        dt = inDisk > 0.5 ? min(dt, 0.08 + 0.025*rr) : dt;
        if (inDisk > 0.5) {
            // glowing gas: dense in the midplane, swirling, hotter further in
            float ph = atan2(pos.z, pos.x);
            float om = 2.2*pow(rr, -1.5);
            float swl = 0.55 + 0.45*sin(ph*3 + 10*log(rr) - q4*om*6);
            swl *= 0.6 + 0.4*sin(ph*7 - 18*log(rr) - q4*om*9 + 1.3 + pos.y*3);
            swl *= 0.55 + 0.45*sin(rr*9 + sin(ph*5 - q4*om*4)*1.5);
            float yy = pos.y/H;
            float rho = exp(-yy*yy)*saturate((rr - 2.4)*2)*saturate((17 - rr)*0.3)*(0.35 + 0.65*swl);
            float temp = 1.5*pow(2.6/rr, 0.55)*(0.9 + 0.2*q5 + 0.5*q3*exp(-(rr - 2.6)*0.3));
            float3 tang = float3(-pos.z, 0, pos.x)/rr;
            float dop = 1 + 0.55*dot(tang, -normalize(v))*sqrt(2.6/rr);
            float a = 1 - exp(-rho*dt*0.9);
            col += trans*blackbody(temp*dop)*min(pow(dop, 3), 3)*a*1.3;
            trans *= 1 - a*0.6;
            if (trans < 0.01) break;
        }
        v += -1.5*h2*pos/pow(r, 5)*dt;
        pos += v*dt;
        if (r < 1.0) break;
        if (r > 60) { esc = 1; break; }
    }
    if (esc > 0.5) col += trans*stars(normalize(v));
    ret = 1 - exp(-col*1.1);
""",
)


MENGER_PRE = H21 + LOOKAT + """
float mbox(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
float2 menger(float3 p, float tw)
{
    // infinite KIFS sponge: a solid lattice carved by Menger crosses at five scales;
    // the deeper scales twist a little (tw) like a kaleidoscopic IFS. y = deepest cut
    float d = -100;
    float s = 1;
    float trap = 0;
    for (int m = 0; m < 5; m++) {
        float3 a = (p*s - 2*floor(p*s*0.5)) - 1;
        if (m > 1) {
            // twist each small cell about its own centre (keeps the main shafts open)
            float cs = cos(tw*(m - 1)), sn = sin(tw*(m - 1));
            a = float3(a.x*cs - a.y*sn, a.x*sn + a.y*cs, a.z);
        }
        s *= 3;
        float3 r = abs(1 - 3*abs(a));
        float da = max(r.x, r.y);
        float db = max(r.y, r.z);
        float dc = max(r.z, r.x);
        float c = (min(da, min(db, dc)) - 1)/s;
        if (c > d) { d = c; trap = m; }
    }
    return float2(d, trap);
}
float scene(float3 p, float tw) { return menger(p*0.125, tw).x*8; }
"""

PRESETS["Claude - KIFS Megastructure"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0; tw = 0;"],
    frame=BEAT + [
        "fz = fz + 0.05 + 0.05*bass_att + 0.18*punch;",
        "tw = tw*0.97 + 0.03*(0.03*sin(time*0.07) + 0.02*(mid_att - 1));",
        "q1 = fz; q2 = tw; q3 = punch; q4 = time; q5 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=MENGER_PRE,
    comp="""
    // flying down the main shaft of an endless Menger/KIFS megastructure
    """ + SCREEN + """
    float3 ro = float3(0.9*sin(q1*0.07), 0.9*cos(q1*0.05), q1);
    float3 ta = ro + float3(1.5*sin(q4*0.06), 1.2*sin(q4*0.045 + 1) + 0.6, 4);
    float3 rd = camRay(ro, ta, 0.4*sin(q4*0.03), p, 0.9);
    float t = 0.05;
    float hit = 0;
    float it = 0;
    for (int i = 0; i < 170; i++) {
        float d = scene(ro + rd*t, q2);
        if (d < 0.0015*t) { hit = 1; break; }
        t += d*0.65;
        it += 1;
        if (t > 80) break;
    }
    float3 fogc = float3(0.015, 0.01, 0.02);
    float3 col = fogc;
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
        float2 e = float2(0.002*t + 0.001, 0);
        float3 n = normalize(float3(scene(pos + e.xyy, q2) - scene(pos - e.xyy, q2), scene(pos + e.yxy, q2) - scene(pos - e.yxy, q2), scene(pos + e.yyx, q2) - scene(pos - e.yyx, q2)));
        float trap = menger(pos*0.125, q2).y;
        float ao = saturate(scene(pos + n*0.25, q2)/0.25)*0.4 + saturate(scene(pos + n*0.9, q2)/0.9)*0.6;
        float3 L = normalize(float3(0.5, 0.8, -0.3));
        float dif = saturate(dot(n, L))*0.8 + 0.25 + 0.3*saturate(dot(n, -rd));
        float3 base = float3(0.62, 0.66, 0.64);
        col = base*dif*(0.3 + 0.7*ao)*(1 - it/200);
        // magenta and green light bleeding out of the deepest holes
        float3 acc = h21(floor(pos.xy*0.125) + floor(pos.z*0.125)*3.7) > 0.5 ? float3(1.0, 0.1, 0.7) : float3(0.2, 1.0, 0.4);
        float fine = step(3.5, trap);
        col += acc*fine*(1 - ao)*(0.04 + 0.25*q3)*exp(-t*0.08);
        // circuit lines on the 16/9 grid light up in waves with the bass, colour drifts
        float3 gq = abs(frac(pos*0.5625) - 0.5);
        float gl = min(min(gq.x + gq.y, gq.y + gq.z), gq.z + gq.x);
        float wave = 0.5 + 0.5*sin(pos.z*0.35 - q4*5);
        float3 lc = 0.5 + 0.5*cos(6.2832*(q4*0.03 + pos.z*0.005 + float3(0, 0.33, 0.67)));
        col += lc*exp(-gl*60)*(0.05 + 0.9*q5*wave*wave + 1.4*q3)*exp(-t*0.04);
        col = lerp(col, fogc, 1 - exp(-t*0.035));
    }
    ret = 1 - exp(-col*1.7);
""",
)


# ---------------------------------------------------------------- ferrofluid (ray-marched)
# Glossy black fluid whose spikes stand up with the bass. Spikes sit on a cube-map
# grid over the blob's sphere (one spike per cell, so each SDF step costs one spike).
FERRO_PRE = H21 + LOOKAT + """
float spikeField(float3 n, float H, float G, float seed)
{
    float3 a = abs(n);
    float3 f;
    float2 u;
    if (a.x > a.y && a.x > a.z) { u = n.yz/a.x; f = float3(sign(n.x), 0, 0); }
    else if (a.y > a.z) { u = n.xz/a.y; f = float3(0, sign(n.y), 0); }
    else { u = n.xy/a.z; f = float3(0, 0, sign(n.z)); }
    float2 cc = (floor(u*G) + 0.5)/G;
    float3 cd = a.x > a.y && a.x > a.z ? float3(f.x, cc.x, cc.y) : (a.y > a.z ? float3(cc.x, f.y, cc.y) : float3(cc.x, cc.y, f.z));
    cd = normalize(cd);
    float w = 0.9/G;
    float g = saturate(1 - length(n - cd)/w);
    float hv = 0.55 + 0.45*h21(floor(u*G) + f.xy*7 + f.z*13 + seed);
    return H*hv*g*g*g;
}
float blob(float3 p, float R, float H, float G, float seed)
{
    float l = length(p);
    return (l - R - spikeField(p/max(l, 0.001), H, G, seed)*R)*0.5;
}
float3 envCol(float3 d, float hue)
{
    // studio: dark room, two coloured softboxes and a hot key light
    float3 c1 = 0.5 + 0.5*cos(6.2832*(hue + float3(0, 0.33, 0.67)));
    float3 c2 = 0.5 + 0.5*cos(6.2832*(hue + 0.45 + float3(0, 0.33, 0.67)));
    float3 col = float3(0.01, 0.01, 0.015) + float3(0.04, 0.04, 0.05)*saturate(d.y);
    col += c1*pow(saturate(dot(d, normalize(float3(-0.8, 0.4, 0.3)))), 4)*1.8;
    col += c2*pow(saturate(dot(d, normalize(float3(0.8, 0.2, 0.4)))), 4)*1.8;
    col += float3(1, 0.97, 0.9)*pow(saturate(dot(d, normalize(float3(0.1, 1, -0.3)))), 40)*3;
    return col;
}
float3 ferroShade(float3 rd, float3 n, float hue)
{
    float fr = 0.04 + 0.96*pow(1 - saturate(dot(n, -rd)), 5);
    return envCol(reflect(rd, n), hue)*(0.25 + 0.75*fr) + float3(0.005, 0.005, 0.008);
}
"""

def _ferro(name, scene, cam, extra_frame=(), steps=110):
    PRESETS[name] = dict(
        ps=3,
        init=BEAT_INIT + ["sp = 0; hu = 0; hh = 0;"],
        frame=BEAT + [
            "hh = max(hh*0.9, min(bass_att*0.5 + 0.6*punch, 1.4));",
            "sp = sp + 0.004 + 0.01*mid_att;",
            "hu = hu + 0.001 + 0.002*treb_att + isbeat*0.05;",
            "q1 = hh; q2 = sp; q3 = punch; q4 = hu; q5 = time;",
        ] + list(extra_frame),
        warp="""
    ret = 0;
""",
        comp_pre=FERRO_PRE + scene,
        comp="""
    """ + SCREEN + cam + f"""
    float t = 0.1;
    float hit = 0;
    for (int i = 0; i < {steps}; i++) {{
        float d = sceneF(ro + rd*t);
        if (d < 0.0008*t) {{ hit = 1; break; }}
        t += d;
        if (t > 30) break;
    }}
    float3 col = envCol(rd, q4)*0.35;
    if (hit > 0.5) {{
        float3 pos = ro + rd*t;
        float2 e = float2(0.002, 0);
        float3 n = normalize(float3(sceneF(pos + e.xyy) - sceneF(pos - e.xyy), sceneF(pos + e.yxy) - sceneF(pos - e.yxy), sceneF(pos + e.yyx) - sceneF(pos - e.yyx)));
        col = ferroShade(rd, n, q4);
    }}
    ret = 1 - exp(-col*(1.4 + 0.6*q3));
""",
    )

_ferro("Claude - Ferrofluid Spikes", """
float sceneF(float3 p)
{
    float a = q2;
    p = float3(p.x*cos(a) - p.z*sin(a), p.y, p.x*sin(a) + p.z*cos(a));
    return blob(p, 1.0, 0.2 + 0.7*q1, 2.5, 0);
}
""", """
    float3 ro = float3(4.6*sin(q5*0.07), 0.8 + 0.6*sin(q5*0.05), -4.6*cos(q5*0.07));
    float3 rd = camRay(ro, float3(0, 0, 0), 0, p, 1.6);
""")

_ferro("Claude - Ferrofluid Twins", """
float sceneF(float3 p)
{
    // two spiky drops orbiting each other, merging when they touch
    float a = q2*2;
    float3 c1 = float3(1.1*cos(a), 0.2*sin(a*1.3), 1.1*sin(a));
    float d1 = blob(p - c1, 0.75, 0.2 + 0.6*q1, 2, 1);
    float d2 = blob(p + c1, 0.75, 0.2 + 0.6*q1, 2, 7);
    float k = 0.35;
    float h = saturate(0.5 + 0.5*(d2 - d1)/k);
    return lerp(d2, d1, h) - k*h*(1 - h);
}
""", """
    float3 ro = float3(4.5*sin(q5*0.05), 1.4, -4.5*cos(q5*0.05));
    float3 rd = camRay(ro, float3(0, 0, 0), 0, p, 1.5);
""")

_ferro("Claude - Ferrofluid Pool", """
float sceneF(float3 p)
{
    // a dish of fluid: spikes stand up in a hex grid, tallest in the middle
    float2 g = p.xz*1.3;
    float2 r = float2(1, 1.732);
    float2 h = r*0.5;
    float2 a = g - r*floor(g/r + 0.5);
    float2 b = g - h - r*floor((g - h)/r + 0.5);
    float2 cc = dot(a, a) < dot(b, b) ? a : b;
    float2 id = g - cc;
    float rr = length(p.xz);
    float H = (0.1 + 0.9*q1)*exp(-rr*rr*0.15)*(0.6 + 0.4*h21(id + 3.3));
    float sp = H*pow(saturate(1 - length(cc)*1.9), 2.5);
    float bulge = 0.25*exp(-rr*rr*0.3)*(0.5 + q1);
    return (p.y - sp - bulge)*0.4;
}
""", """
    float3 ro = float3(4.2*sin(q5*0.04), 2.6 + 0.4*sin(q5*0.07), -4.2*cos(q5*0.04));
    float3 rd = camRay(ro, float3(0, 0.3, 0), 0, p, 1.4);
""", steps=140)

# ---------------------------------------------------------------- more megastructures + net dive
def _march(fn, steps, tmax, fac="0.8", eps="0.0015*t"):
    return f"""
    float t = 0.05;
    float hit = 0;
    float it = 0;
    for (int i = 0; i < {steps}; i++) {{
        float d = {fn}(ro + rd*t);
        if (d < {eps}) {{ hit = 1; break; }}
        t += d*{fac};
        it += 1;
        if (t > {tmax}) break;
    }}"""

def _normal(fn):
    return f"""
        float2 e = float2(0.002 + 0.0005*t, 0);
        float3 n = normalize(float3({fn}(pos + e.xyy) - {fn}(pos - e.xyy), {fn}(pos + e.yxy) - {fn}(pos - e.yxy), {fn}(pos + e.yyx) - {fn}(pos - e.yyx)));"""

HUECOL = "float3 hueC(float h) { return 0.5 + 0.5*cos(6.2832*(h + float3(0, 0.33, 0.67))); }"

# ---------------------------------------------------------------- backrooms
# Endless mono-yellow office maze: wallpaper, damp carpet, drop ceiling with buzzing
# fluorescent panels that flicker on the beat. Camera walks a hallway and looks around.
BACK_PRE = H21 + LOOKAT + """
float bxb(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
float edgeW(float3 lp, float2 id, float zdir)
{
    // a wall on a cell edge, 5 long, with a doorway at a random spot (or none)
    float pr = h21(id + zdir*17.3);
    float door = (h21(id + 5.1 + zdir*3.7) - 0.5)*2.6;
    float w = bxb(lp - float3(0, 1.4, 0), float3(0.08, 1.45, 2.56));
    float dw = bxb(lp - float3(0, 1.05, door), float3(0.3, 1.05, 0.55 + 0.6*step(0.75, h21(id + 9.9))));
    w = max(w, -dw);
    return pr > 0.35 ? w : 9;
}
float backS(float3 p)
{
    float2 c = floor(p.xz/5 + 0.5);
    float3 l = float3(p.x - c.x*5, p.y, p.z - c.y*5);
    float d = min(p.y, 2.75 - p.y);
    // walls along z on x-edges
    d = min(d, edgeW(float3(l.x - 2.5, l.y, l.z), float2(c.x, c.y), 0));
    d = min(d, edgeW(float3(l.x + 2.5, l.y, l.z), float2(c.x - 1, c.y), 0));
    // walls along x on z-edges, never across the hallway column
    float hall = abs(c.x) < 0.5 ? 9 : 0;
    d = min(d, hall + edgeW(float3(l.z - 2.5, l.y, l.x), float2(c.x, c.y), 1));
    d = min(d, hall + edgeW(float3(l.z + 2.5, l.y, l.x), float2(c.x, c.y - 1), 1));
    // square pillars at some corners
    float3 cp = float3(abs(l.x) - 2.5, l.y, abs(l.z) - 2.5);
    float pil = bxb(cp - float3(0, 1.4, 0), float3(0.22, 1.45, 0.22));
    d = min(d, (h21(c + 2.2) > 0.6 && abs(c.x) > 0.5) ? pil : 9);
    float2 m = 2.55 - abs(l.xz);
    return min(d, min(m.x, m.y) + 0.3);
}
float lampOn(float2 id)
{
    float base = step(0.12, h21(id + 1.7));
    float flick = step(0.88, h21(id + floor(q5*14) + 3.1))*step(0.7, h21(id + 4.4));
    float beat = step(0.75, h21(id + floor(q1*3)))*q3;
    return base*(1 - flick)*(1 - 0.85*beat);
}
"""

PRESETS["Claude - Backrooms"] = dict(
    ps=3,
    init=BEAT_INIT + ["wz = 0; bb = 0;"],
    frame=BEAT + [
        "wz = wz + 0.016 + 0.012*bass_att;",
        "bb = bb + isbeat;",
        "q1 = bb; q2 = wz; q3 = punch; q4 = min(bass_att, 1.6); q5 = time;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=BACK_PRE,
    comp="""
    """ + SCREEN + """
    float zz = q2;
    float yaw = 0.55*sin(q5*0.09) + 0.35*sin(q5*0.23);
    float3 ro = float3(0.35*sin(q5*0.05), 1.55 + 0.025*sin(zz*9), zz);
    float3 rd = camRay(ro, ro + float3(sin(yaw), -0.04 + 0.04*sin(q5*0.11), cos(yaw)), 0.015*sin(zz*4.5), p, 1.25);
""" + _march("backS", 140, 45, fac="0.9", eps="0.0008*t + 0.0005") + """
    float3 fogc = float3(0.42, 0.38, 0.2);
    float3 col = fogc;
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
""" + _normal("backS") + """
        // nearest ceiling panel (2.5 grid) lights the room
        float2 li = floor(pos.xz/2.5);
        float2 lc = (li + 0.5)*2.5;
        float on = lampOn(li);
        float2 l0 = floor(pos.xz/2.5 - 0.5);
        float lit = 0.16;
        for (int k = 0; k < 4; k++) {
            float2 lk = l0 + float2(k - 2*floor(k*0.5), floor(k*0.5));
            float2 cc = (lk + 0.5)*2.5;
            float3 lv = float3(cc.x, 2.7, cc.y) - pos;
            float ll = length(lv);
            float lam = 0.35 + 0.65*saturate(dot(n, lv/ll));
            lit += lampOn(lk)*(0.6 + 0.15*q4)*lam/(1 + ll*ll*0.15);
        }
        float ao = saturate(backS(pos + n*0.35)/0.35);
        float3 alb;
        if (pos.y < 0.01) {
            // damp carpet
            float nz = h21(floor(pos.xz*30));
            float stain = h21(floor(pos.xz*0.4));
            float sr = length(frac(pos.xz*0.4) - 0.5 + 0.15*sin(pos.zx*3));
            alb = float3(0.5, 0.45, 0.26)*(0.85 + 0.15*nz)*(1 - 0.18*step(0.75, stain)*smoothstep(0.35, 0.1, sr));
        } else if (pos.y > 2.74) {
            // drop ceiling tiles and the panels themselves
            float2 tg = abs(frac(pos.xz/1.25) - 0.5);
            alb = float3(0.75, 0.72, 0.6)*(1 - 0.35*step(0.47, max(tg.x, tg.y)));
            float2 pd = abs(pos.xz - lc);
            float panel = step(pd.x, 0.3)*step(pd.y, 0.6);
            alb += panel*float3(1.6, 1.6, 1.4)*(0.08 + on*(0.9 + 0.3*q4));
            lit = lerp(lit, 1, panel);
        } else {
            // yellow wallpaper with faint stripes and a skirting board
            float u = pos.x*n.z + pos.z*n.x;
            float st = 0.92 + 0.08*step(0.5, frac(u*3));
            float dot2 = step(0.8, h21(floor(float2(u*12, pos.y*12))));
            alb = float3(0.78, 0.7, 0.36)*st*(1 - 0.06*dot2);
            alb *= 1 - 0.3*step(pos.y, 0.12);
        }
        col = alb*lit*(0.45 + 0.55*ao);
        col = lerp(col, fogc*0.9, 1 - exp(-t*0.045));
    }
    // camcorder look: grain, vignette, scanlines
    col += (h21(uv*texsize.xy + frac(q5*7.3)*100) - 0.5)*0.06;
    col *= 1 - 0.55*dot(p, p);
    col *= 0.93 + 0.07*sin(uv.y*texsize.y*1.5708);
    ret = 1 - exp(-col*1.8);
"""
)

# ---------------------------------------------------------------- disco kiss
# 1995 eurodance-video CGI: a giant chrome lipstick mouth that parts with the bass and
# puckers on the beat, floating over a scrolling checker floor under rave lasers.
KISS_PRE = H21 + LOOKAT + "float3 hueC(float h) { return 0.5 + 0.5*cos(6.2832*(h + float3(0, 0.33, 0.67))); }" + """
float lipD(float3 p, float yc, float ry, float zc, float rz, float s)
{
    ry = max(ry, 0.004);
    rz = max(rz, 0.004);
    float2 q = float2((p.y - yc)/ry, (p.z - zc)/rz);
    return (length(q) - 1)*min(ry, rz)*0.8;
}
float lips(float3 p)
{
    float L = 0.85 - 0.22*q3;
    float xx = p.x/L;
    float s = sqrt(saturate(1 - xx*xx));
    float ax = abs(p.x);
    float smile = 0.07*xx*xx;
    float zc = 0.1*xx*xx - 0.12*q3*s;
    float op = 0.012 + 0.07*q1*s;
    // upper lip with a cupid's bow
    float ru = 0.12*s*(1 + 0.35*exp(-(ax - 0.17)*(ax - 0.17)/0.012) - 0.3*exp(-p.x*p.x/0.003));
    float du = lipD(p, op + smile + ru, ru, zc, 0.13*s + 0.02, s);
    // fuller lower lip
    float rl = 0.125*pow(s, 0.8);
    float dl = lipD(p, -op + smile - rl, rl, zc - 0.01, 0.16*s + 0.02, s);
    float d = min(du, dl);
    d = max(d, ax - L);
    return d;
}
float sceneK(float3 p)
{
    float a = 0.35*sin(q5*0.23);
    p = float3(p.x*cos(a) - p.z*sin(a), p.y, p.x*sin(a) + p.z*cos(a));
    float b = 0.12*sin(q5*0.31);
    p = float3(p.x*cos(b) - p.y*sin(b), p.x*sin(b) + p.y*cos(b), p.z);
    return lips(p/1.6)*1.6;
}
float3 rave(float3 d)
{
    // purple-to-magenta sky, a rotating fan of rainbow lasers, sparkles
    float3 col = lerp(float3(0.05, 0.0, 0.12), float3(0.5, 0.02, 0.35), saturate(1 - abs(d.y)*2.5));
    float an = atan2(d.x, d.y + 0.35);
    float fan = an*7 + q5*0.6 + q2*4;
    float beam = pow(abs(cos(fan)), 60)*saturate(d.z*2 + 0.3);
    col += hueC(q2 + an*0.3)*beam*(0.35 + 1.4*q4);
    float an2 = atan2(d.x, -d.y + 0.2);
    float beam2 = pow(abs(cos(an2*5 - q5*0.45)), 80)*saturate(d.z*2);
    col += hueC(q2 + 0.5)*beam2*(0.2 + 0.9*q4);
    float2 sv = float2(atan2(d.x, d.z), d.y)*90;
    float2 sg = floor(sv);
    float2 sf = frac(sv) - 0.5;
    col += step(0.985, h21(sg))*exp(-dot(sf, sf)*40)*(0.6 + 0.6*sin(q5*4 + h21(sg + 3)*20));
    return col;
}
float3 floorC(float3 ro, float3 rd)
{
    float t = (-1.5 - ro.y)/rd.y;
    float3 pos = ro + rd*t;
    float2 g = float2(pos.x, pos.z - q6*3);
    float2 c = floor(g);
    float ch = (c.x + c.y) - 2*floor((c.x + c.y)*0.5);
    float3 tile = lerp(float3(0.02, 0.0, 0.05), hueC(q2 + 0.15 + 0.08*h21(c))*0.5, ch);
    float2 f = abs(frac(g) - 0.5);
    float edge = exp(-(0.5 - max(f.x, f.y))*40);
    tile += hueC(q2 + 0.6)*edge*(0.4 + q4);
    return lerp(tile, rave(rd)*0.6, 1 - exp(-t*0.06));
}
"""

PRESETS["Claude - Disco Kiss"] = dict(
    ps=3,
    init=BEAT_INIT + ["op = 0; pk = 0; hu = 0; fz = 0;"],
    frame=BEAT + [
        "op = max(op*0.85, min(bass_att*0.6, 1.3));",
        "pk = max(pk*0.9, punch);",
        "hu = hu + 0.0007 + 0.0015*treb_att + isbeat*0.11;",
        "fz = fz + 0.01 + 0.02*bass_att;",
        "q1 = op; q2 = hu; q3 = pk; q4 = min(mid_att*0.6 + punch, 1.6); q5 = time; q6 = fz;",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=KISS_PRE,
    comp="""
    """ + SCREEN + """
    float ca = 0.65*sin(q5*0.11);
    float3 ro = float3(3.7*sin(ca), 0.3 + 0.45*sin(q5*0.07), -3.7*cos(ca));
    float3 rd = camRay(ro, float3(0, 0, 0), 0.08*sin(q5*0.13), p, 1.7);
    float3 col = rd.y < -0.01 ? floorC(ro, rd) : rave(rd);
""" + _march("sceneK", 110, 12, fac="0.9", eps="0.0008*t") + """
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
        float2 e = float2(0.002, 0);
        float3 n = normalize(float3(sceneK(pos + e.xyy) - sceneK(pos - e.xyy), sceneK(pos + e.yxy) - sceneK(pos - e.yxy), sceneK(pos + e.yyx) - sceneK(pos - e.yyx)));
        float3 rf = reflect(rd, n);
        float3 env = rf.y < -0.01 ? floorC(pos, rf) : rave(rf);
        float fr = 0.25 + 0.75*pow(1 - saturate(dot(n, -rd)), 3);
        // candy-chrome lipstick: hot pink tint that drifts with the hue
        float3 tint = lerp(float3(1.0, 0.15, 0.45), hueC(q2 + 0.9), 0.25);
        col = env*tint*1.6*fr + tint*(0.12 + 0.35*saturate(dot(n, normalize(float3(0.2, 0.7, -0.7)))));
        col += float3(1, 0.9, 0.95)*pow(saturate(dot(rf, normalize(float3(0.3, 0.8, -0.5)))), 60)*2.5;
        col += hueC(q2 + 0.3)*pow(saturate(dot(rf, normalize(float3(-0.7, 0.1, -0.6)))), 20)*1.2;
    }
    col += float3(1, 0.85, 0.95)*0.12*q3*q3;
    col *= 0.88 + 0.12*sin(uv.y*texsize.y*1.5708);
    ret = 1 - exp(-col*1.6);
"""
)


PRESETS["Claude - Megastructure Shaft"] = dict(
    ps=3,
    init=BEAT_INIT + ["fy = 0; hu = 0;"],
    frame=BEAT + [
        "fy = fy + 0.05 + 0.05*bass_att + 0.2*punch;",
        "hu = hu + 0.0008 + 0.002*treb_att + isbeat*0.06;",
        "q1 = fy; q2 = hu; q3 = punch; q4 = time; q5 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=H21 + LOOKAT + HUECOL + """
float bxs(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
float panelDepth(float2 c) { return 0.3 + 2.2*h21(c + 4.1)*h21(c + 9.7); }
float shaft(float3 p)
{
    // a square shaft 20 wide, walls covered in protruding panels, corner pipes,
    // and girders spanning it every 24 units
    float2 a = abs(p.xz);
    float u = a.x > a.y ? p.z + 40*sign(p.x) : p.x + 80*sign(p.z);
    float2 c = floor(float2(u, p.y)/2.5);
    float2 lc = float2(u, p.y) - c*2.5 - 1.25;
    float d = (10 - panelDepth(c)) - max(a.x, a.y);
    d = min(d, min(1.25 - abs(lc.x), 1.25 - abs(lc.y)) + 0.15);
    d = max(d, 7 - max(a.x, a.y) - 0.0);
    d = min(d, 10 - max(a.x, a.y) + 0.0) ;
    d = min(d, length(a - float2(8.3, 8.3)) - 0.9);
    float yl = p.y - 24*floor(p.y/24 + 0.5);
    float k = floor(p.y/24 + 0.5);
    float gz = (h21(float2(k, 3)) > 0.5 ? 1 : -1)*(5 + 3*h21(float2(k, 4)));
    float gx = (h21(float2(k, 5)) > 0.5 ? 1 : -1)*(5 + 3*h21(float2(k, 6)));
    d = min(d, bxs(float3(p.x, yl, p.z - gz), float3(10, 0.5, 0.6)));
    d = min(d, bxs(float3(p.x - gx, yl - 1.6, p.z), float3(0.5, 0.4, 10)));
    return d;
}
""",
    comp="""
    // falling down an endless industrial shaft; panel lights pulse down the walls with the beat
    """ + SCREEN + """
    float3 ro = float3(2.5*sin(q4*0.11), -q1, 2.5*cos(q4*0.09));
    float3 ta = ro + float3(3*sin(q4*0.05), -6, 3*cos(q4*0.05));
    float3 rd = camRay(ro, ta, q4*0.05, p, 1.0);
""" + _march("shaft", 150, 160) + """
    float3 fogc = hueC(q2)*0.04 + float3(0.01, 0.01, 0.015);
    float3 col = fogc;
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
""" + _normal("shaft") + """
        float2 a = abs(pos.xz);
        float u = a.x > a.y ? pos.z + 40*sign(pos.x) : pos.x + 80*sign(pos.z);
        float2 c = floor(float2(u, pos.y)/2.5);
        float3 base = float3(0.3, 0.31, 0.33)*(0.7 + 0.3*h21(c + 1.1));
        float dif = 0.25 + 0.75*saturate(dot(n, normalize(float3(0.3, 1, 0.2))));
        float ao = saturate(shaft(pos + n*0.4)/0.4);
        col = base*dif*(0.35 + 0.65*ao)*(1 - it/220);
        // lit panels: a band of light sweeps down the shaft and flares on kicks
        float lit = step(0.72, h21(c + 6.6))*step(abs(n.y), 0.5);
        float sweep = exp(-abs(frac((pos.y + q4*6)/40) - 0.5)*6);
        float2 lc = float2(u, pos.y) - c*2.5 - 1.25;
        float inset = step(max(abs(lc.x), abs(lc.y)), 0.9);
        col += hueC(q2 + h21(c)*0.25)*lit*inset*(0.25 + 1.2*sweep*q5 + 1.5*q3);
        col = lerp(col, fogc, 1 - exp(-t*0.02));
    }
    ret = 1 - exp(-col*1.8);
""",
)

PRESETS["Claude - Megastructure Lattice"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0; hu = 0;"],
    frame=BEAT + [
        "fz = fz + 0.08 + 0.07*bass_att + 0.25*punch;",
        "hu = hu + 0.0008 + 0.002*treb_att + isbeat*0.06;",
        "q1 = fz; q2 = hu; q3 = punch; q4 = time; q5 = min(bass_att, 2);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=H21 + LOOKAT + HUECOL + """
float latt(float3 p)
{
    // endless space frame: square girders along every cell edge (cells 12 wide)
    // plus diagonal bracing on the horizontal faces
    float3 q = p - 16*floor(p/16 + 0.5);
    float3 a = 8 - abs(q);
    float w = 0.55;
    float d = max(a.x, a.y) - w;
    d = min(d, max(a.y, a.z) - w);
    d = min(d, max(a.z, a.x) - w);
    // chunky nodes where girders meet
    d = min(d, max(a.x, max(a.y, a.z)) - 1.2);
    return d;
}
""",
    comp="""
    // cruising through an endless girder lattice; light pulses race along the beams
    """ + SCREEN + """
    float3 ro = float3(3*sin(q1*0.05), 2.5*sin(q1*0.037 + 1), q1);
    float3 ta = ro + float3(2*sin(q4*0.07), 1.5*sin(q4*0.05), 8);
    float3 rd = camRay(ro, ta, 0.3*sin(q4*0.04), p, 1.0);
""" + _march("latt", 140, 200) + """
    float3 fogc = hueC(q2 + 0.5)*0.03 + float3(0.008, 0.008, 0.012);
    float3 col = fogc;
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
""" + _normal("latt") + """
        float dif = 0.2 + 0.8*saturate(dot(n, normalize(float3(-0.4, 0.8, 0.3))));
        float ao = saturate(latt(pos + n*0.5)/0.5);
        col = float3(0.22, 0.23, 0.26)*dif*(0.4 + 0.6*ao);
        // light strips running along each girder, pulses travelling on the beat
        float3 q = pos - 16*floor(pos/16 + 0.5);
        float3 a = 8 - abs(q);
        float along = a.x < 0.7 && a.y < 0.7 ? pos.z : (a.y < 0.7 && a.z < 0.7 ? pos.x : pos.y);
        float node = step(max(a.x, max(a.y, a.z)), 1.3);
        float3 fq = abs(q) - 8 + 0.55;
        float edgeLine = exp(-min(abs(fq.x), min(abs(fq.y), abs(fq.z)))*25);
        float strip = edgeLine*(1 - node);
        float pulse = exp(-abs(frac(along/48 - q4*0.4) - 0.5)*10);
        float3 cell = floor(pos/16 + 0.5);
        col += hueC(q2 + h21(cell.xz + cell.y)*0.3)*strip*(0.08 + 1.3*pulse*q5 + 1.6*q3);
        col = lerp(col, fogc, 1 - exp(-t*0.018));
    }
    ret = 1 - exp(-col*1.8);
""",
)

PRESETS["Claude - Net Dive"] = dict(
    ps=3,
    init=BEAT_INIT + ["fz = 0;"],
    frame=BEAT + [
        "fz = fz + 0.07 + 0.06*bass_att + 0.25*punch;",
        "q1 = fz; q3 = punch; q4 = time; q5 = min(bass_att, 2); q6 = time*(1 + 0.5*bass_att);",
    ],
    warp="""
    ret = 0;
""",
    comp_pre=H21 + LOOKAT + """
float bxn(float3 p, float3 b) { float3 q = abs(p) - b; return length(max(q, 0)) + min(max(q.x, max(q.y, q.z)), 0); }
float nTop(float2 c) { float r = h21(c + 2.3); return abs(c.x) < 1.5 ? -30 : 2 + 30*r*r; }
float2 nHalf(float2 c) { return float2(1.4 + 1.2*h21(c + 8.1), 1.4 + 1.2*h21(c + 4.4)); }
float net(float3 p)
{
    // a data city: blocks on a 6-unit grid, a clear avenue along z
    float2 c = floor(p.xz/6);
    float2 lp = p.xz - c*6 - 3;
    float top = nTop(c);
    float2 hw = nHalf(c);
    float d = bxn(float3(lp.x, p.y - (top - 10)*0.5, lp.y), float3(hw.x, (top + 10)*0.5, hw.y));
    float2 wall = 3 - abs(lp);
    d = min(d, min(wall.x, wall.y) + 0.2);
    return min(d, p.y + 2);
}
float glyph(float2 g, float seed)
{
    // a 3x5 dot-matrix character, different per cell
    float2 f = frac(g);
    float2 b = floor(f*float2(3, 5));
    return step(0.45, h21(b + seed*7.3))*step(0.12, f.x)*step(0.1, f.y);
}
""",
    comp="""
    // diving through a cyberspace city: wireframe blocks, digital rain on every wall
    """ + SCREEN + """
    float3 ro = float3(0.8*sin(q1*0.06), 2.2 + 1.2*sin(q1*0.04), q1);
    float3 ta = ro + float3(1.5*sin(q4*0.09), 0.4 + 0.8*sin(q4*0.06), 6);
    float3 rd = camRay(ro, ta, 0.15*sin(q4*0.07), p, 1.0);
""" + _march("net", 140, 120, "0.9", "min(0.0015*t + 0.001, 0.05)") + """
    float3 col = float3(0.0, 0.01, 0.01) + float3(0.0, 0.05, 0.04)*saturate(1 - abs(rd.y)*3);
    if (hit > 0.5) {
        float3 pos = ro + rd*t;
""" + _normal("net") + """
        float2 c = floor(pos.xz/6);
        float2 lp = pos.xz - c*6 - 3;
        float2 hw = nHalf(c);
        float top = nTop(c);
        float3 green = float3(0.2, 1.0, 0.45);
        float3 cyan = float3(0.3, 0.9, 1.0);
        if (pos.y < -1.95) {
            // floor: a glowing grid
            float2 g = abs(frac(pos.xz*0.5) - 0.5);
            col = cyan*exp(-min(g.x, g.y)*40)*0.5 + float3(0, 0.02, 0.02);
        } else {
            // walls: digital rain columns of glyphs, edges drawn as bright lines
            float a = abs(n.x) > 0.5 ? pos.z : pos.x;
            float2 g = float2(a*3, pos.y*2);
            float colId = floor(g.x) + c.x*31 + c.y*17;
            float sp = 2 + 4*h21(float2(colId, 1));
            float head = frac(pos.y*0.06 + q6*sp*0.06 + h21(float2(colId, 2)));
            float trail = pow(head, 6);
            float ch = glyph(g, floor(g.y) + floor(q6*sp*0.6)*step(0.92, trail) + colId);
            col = green*ch*(0.06 + 1.4*trail) + float3(0, 0.015, 0.01);
            float ex = abs(abs(lp.x) - hw.x), ez = abs(abs(lp.y) - hw.y), et = abs(pos.y - top);
            float edge = min(min(ex + ez, ex + et), ez + et);
            col += cyan*exp(-edge*12)*(0.8 + 1.5*q3 + 0.4*q5);
        }
        col = lerp(col, float3(0.0, 0.02, 0.02), 1 - exp(-t*0.03));
    }
    ret = 1 - exp(-col*1.6);
""",
)

for _name, _spec in PRESETS.items():
    if _name.startswith("Classic - "):
        classic_react(_spec)


if __name__ == "__main__":
    for name, spec in PRESETS.items():
        out_path(slug(name)).write_text(render(spec))
        print("wrote", name)
