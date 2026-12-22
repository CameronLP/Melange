#!/usr/bin/env python3
"""Fly-over landscapes built on martin's "city lights v2" engine.

martin's preset draws a flat 2D map in the warp shader, then the comp shader
projects every screen pixel onto that map from a moving camera and relief-maps
the map's red channel into height. This script keeps his camera (all per-frame
code: tempo tracker, heading, pitch, altitude -> q5..q19, q30) and his
project()/relief loop, and swaps in a different world:

  warp  -> writes the world map: r = height, g/b = material masks/emissive
  comp  -> relief-projects it (martin's loop, smooth instead of stepped),
           lights it from the height gradient, fogs it into a sky

The map must tile (the camera wanders forever over a wrapping texture), so
every pattern uses integer frequencies of uv or tiling noise textures.

Run:  python3 tools/presets/make_worlds.py   (needs the Cream of the Crop pack)
"""
from pathlib import Path

from categories import CREAM, out_path

PACK = CREAM
SRC = PACK / "Geometric/City/martin - city lights v2.milk"

# camera tweaks shared with city-lights-flight: faster, lower, looking further ahead
CAMERA = [
    ("fwx = fwx + (speed_)* sin(zang+test)*0.02*dt;", "fwx = fwx + (speed_ + 1.5)* sin(zang+test)*0.04*dt;"),
    ("fwy = fwy + (speed_)* cos(zang+test)*0.02*dt;", "fwy = fwy + (speed_ + 1.5)* cos(zang+test)*0.04*dt;"),
    ("trig = (index%8==0) && is_beat;", "trig = (index%4==0) && is_beat;"),
    ("xang = -0.75 * (1.1-pow(cos(trad1/16),12));", "xang = -0.9 - 0.15*sin(trad1/8);"),
]

# martin's projection, verbatim apart from names; q26 = light angle, q27 = bass glow
COMP_PRE = """sampler sampler_pw_noise_lq;
static const float quality = 8, depth = q30, z0 = 4, scale = 1.0/quality*-depth/z0;
float3 screen3;
float gmask;
static float3 mov = float3(q5, q6, q7);
static float3 t = float3(q14, q15, q16);
static float3 s = float3(q17, q18, q19);
static float3 ts = -cross(s, t);
static float3 pos = float3(q11, q12, q13);
float3 project(float gnd) { float z;
  z = -1/mul(cross(ts, -t), screen3); z = z - gnd;
  gmask = (z >= -6) * (z <= 6);
  return float3(mul(float2x3(ts, t), cross(pos, screen3))*z*gmask*aspect.yx, -z); }"""

COMP_HEAD = """
    screen3 = float3((uv - 0.5)*aspect.xy, 1);
    float gnd = -0.022;
    float3 rsl = project(gnd) + mov;
    for (int m = 1; m <= quality; m++) {
        rsl = project(gnd) + mov;
        gnd += (z0 - 2*z0*GetPixel(rsl.xy).r)*scale;
    }
    rsl = project(gnd) + mov;
    float sky = 1 - gmask;
    float3 c = GetPixel(rsl.xy);
    float h = c.r;
    float2 d = texsize.zw*1.5;
    float hx = GetPixel(rsl.xy + float2(d.x, 0)).r - GetPixel(rsl.xy - float2(d.x, 0)).r;
    float hy = GetPixel(rsl.xy + float2(0, d.y)).r - GetPixel(rsl.xy - float2(0, d.y)).r;
    float3 n = normalize(float3(-hx*40, -hy*40, 1));
    float3 L = normalize(float3(cos(q26), sin(q26), 0.6));
    float dif = saturate(dot(n, L));
    float fog = saturate(pow(rsl.z/3, 2));
"""

# tiling rolling height from integer-frequency sines + tiling noise detail
HEIGHT = """
    float2 u = uv_orig;
    float h = 0.5
      + 0.18*sin(6.2832*(u.x*2 + u.y*1) + 1.3)
      + 0.15*sin(6.2832*(-u.x*1 + u.y*3) + 0.4)
      + 0.10*sin(6.2832*(u.x*4 - u.y*2) + 2.1)
      + 0.08*sin(6.2832*(u.x*3 + u.y*5) + 5.0)
      + 0.06*sin(6.2832*(-u.x*6 + u.y*4) + 3.3)
      + 0.04*sin(6.2832*(u.x*7 + u.y*7) + 1.1);
    h += 0.12*(tex2D(sampler_noise_hq, u*2).x - 0.5) + 0.05*(tex2D(sampler_noise_hq, u*6).x - 0.5);
    h = pow(saturate(h), 1.6);
"""

WORLDS = {
    "mountain-flight": dict(
        about="Golden-hour flight low between snowy peaks, over pine forest, lakes and village lights.",
        camera=[("xang = -0.9 - 0.15*sin(trad1/8);", "xang = -1.22 - 0.08*sin(trad1/8);"),
                ("pos_z = 0.25* (1+0.3*sin(1.2*zang))* aspecty*( 1.5- abs(xang)/2);",
                 "pos_z = 0.075* (1+0.2*sin(1.2*zang))* aspecty*( 1.5- abs(xang)/2);")],
        warp=HEIGHT + """
    // steepen: high ground climbs faster, so peaks tower over the valleys
    h = 0.07 + 0.42*h + 0.48*h*h*h;
    h = max(h, 0.12);
    float forest = smoothstep(0.45, 0.6, tex2D(sampler_noise_hq, u*3).x)*smoothstep(0.13, 0.16, h)*(1 - smoothstep(0.42, 0.5, h));
    float village = step(0.985, tex2D(sampler_pw_noise_lq, u*2).x)*smoothstep(0.13, 0.14, h)*(1 - smoothstep(0.17, 0.19, h));
    ret = float3(h, forest, village*(0.7 + 0.3*sin(time*3 + u.x*200)));
""",
        comp="""
    float3 grass = float3(0.16, 0.24, 0.08), pine = float3(0.04, 0.12, 0.05);
    float3 rock = float3(0.36, 0.30, 0.26), snow = float3(1.0, 0.97, 0.95);
    float3 col = lerp(grass, rock, smoothstep(0.3, 0.45, h));
    col = lerp(col, pine*(0.7 + 0.6*tex2D(sampler_noise_hq, rsl.xy*24).x), c.g);
    col = lerp(col, snow, smoothstep(0.55, 0.62, h + n.x*0.05));
    col *= 0.2 + 1.2*dif*float3(1.0, 0.85, 0.65);
    float water = 1 - smoothstep(0.121, 0.125, h);
    float3 skyc = lerp(float3(1.0, 0.62, 0.38), float3(0.35, 0.45, 0.75), saturate(uv.y*-1.5 + 1.2));
    col = lerp(col, float3(0.03, 0.07, 0.12) + skyc*0.25 + 0.3*pow(saturate(sin(rsl.x*90 + time*2)*sin(rsl.y*70 - time)), 8), water);
    col += c.b*float3(1.0, 0.7, 0.35)*2.5;
    col = lerp(col, skyc, fog*0.75);
    ret = lerp(col, skyc, sky);
""",
    ),
    "night-forest-flight": dict(
        about="Moonlit flight low over a forest canopy and a winding river, with fireflies that swarm on the beat.",
        warp="""
    float2 u = uv_orig;
    // one tree crown per cell of a 40x40 grid (integer grid, so the map tiles)
    float2 cell = floor(u*40);
    float2 f = frac(u*40);
    float4 rnd = tex2D(sampler_pw_noise_lq, (cell + 0.5)/256);
    float r = length(f - (0.3 + 0.4*rnd.xy));
    float crown = saturate(1 - r/(0.35 + 0.25*rnd.z));
    float h = 0.3 + 0.08*sin(6.2832*(u.x*2 + u.y)) + 0.3*sqrt(crown)*(0.6 + 0.4*rnd.w);
    // a river that winds once across the map
    float rd = abs(u.y - 0.5 - 0.08*sin(6.2832*u.x*2) - 0.04*sin(6.2832*u.x*5));
    float river = 1 - smoothstep(0.02, 0.035, rd);
    h = lerp(h, 0.12, river);
    float fly = step(0.996 - 0.006*q27, tex2D(sampler_pw_noise_lq, u*3 + floor(time*3)*float2(0.13, 0.29)).x);
    ret = float3(h, river, fly*(1 - river));
""",
        comp="""
    float3 moon = float3(0.55, 0.65, 1.0);
    float leaf = tex2D(sampler_noise_hq, rsl.xy*30).x;
    float3 col = float3(0.02, 0.06, 0.04)*(0.6 + 0.8*leaf) + moon*0.35*dif*dif;
    float3 water = float3(0.01, 0.02, 0.05) + moon*0.6*pow(saturate(sin(rsl.x*120 + time*3)*sin(rsl.y*80 - time*2)), 10);
    col = lerp(col, water, c.g);
    float glow = c.b + 0.25*(GetPixel(rsl.xy + float2(d.x*2, 0)).b + GetPixel(rsl.xy - float2(d.x*2, 0)).b
                           + GetPixel(rsl.xy + float2(0, d.y*2)).b + GetPixel(rsl.xy - float2(0, d.y*2)).b);
    col += glow*float3(0.8, 1.0, 0.3)*3;
    float3 mist = float3(0.06, 0.08, 0.16);
    col = lerp(col, mist, fog);
    ret = lerp(col, mist + float3(0.02, 0.02, 0.05)*(1 - uv.y), sky);
""",
    ),
    "lava-fields-flight": dict(
        about="Flight over black volcanic ridges and lava rivers; three volcanoes erupt in turn and on big bass hits.",
        camera=[("xang = -0.9 - 0.15*sin(trad1/8);", "xang = -1.1 - 0.12*sin(trad1/8);")],
        frame=["boom = max(boom*0.985, above(bass_att, 1.7)*min(bass_att - 1.2, 1));",
               "q28 = max(pow(max(0, sin(time*0.19)), 10), boom*0.8);",
               "q29 = max(pow(max(0, sin(time*0.23 + 2.1)), 10), boom*0.6);",
               "q31 = max(pow(max(0, sin(time*0.17 + 4.0)), 10), boom);"],
        warp=HEIGHT + """
    float lava = 1 - smoothstep(0.2, 0.26, h);
    h = max(h, 0.2);
    float flow = tex2D(sampler_noise_hq, u*4 + float2(time*0.01, time*0.006)).x;
    float heat = lava*(0.35 + 0.45*flow);
    // three volcanoes at fixed (tiling) map positions; q28/q29/q31 = eruption strength
    float2 vc[3] = { float2(0.23, 0.31), float2(0.71, 0.18), float2(0.52, 0.77) };
    float er[3] = { q28, q29, q31 };
    for (int i = 0; i < 3; i++) {
        float2 dv = u - vc[i];
        dv -= floor(dv + 0.5);
        float r = length(dv);
        float cone = pow(saturate(1 - r/0.2), 1.4);
        float crater = 1 - smoothstep(0.018, 0.028, r);
        h = max(h, 0.2 + 0.78*cone - 0.12*crater);
        // lava streaks running down the flanks while erupting
        float an = atan2(dv.y, dv.x);
        float streak = pow(saturate(sin(an*9 + i*2.0 + 3*tex2D(sampler_noise_hq, dv*3 + i*0.3).x)), 6);
        float flank = smoothstep(0.2, 0.025, r)*streak*smoothstep(0.08, 0.6, er[i]*(1.25 - r*4));
        float pool = crater*(0.4 + 0.6*er[i]);
        lava = max(lava, max(flank, crater));
        heat = max(heat, max(flank*(0.6 + 0.4*er[i]), pool));
    }
    ret = float3(h, lava, heat);
""",
        comp="""
    float3 basalt = float3(0.07, 0.06, 0.06)*(0.5 + tex2D(sampler_noise_hq, rsl.xy*20).x);
    float3 col = basalt*(0.25 + 1.1*dif);
    float heat = saturate(c.b*(0.85 + 0.25*q27));
    // black-body-ish ramp: dark red -> orange -> yellow, never pure white
    float3 lava = float3(0.5, 0.04, 0.0)*smoothstep(0.0, 0.3, heat) + float3(0.6, 0.3, 0.02)*smoothstep(0.3, 0.7, heat)
                + float3(0.3, 0.45, 0.15)*smoothstep(0.7, 1.0, heat);
    col = lerp(col, lava*(1.2 + 0.4*sin(time*2 + rsl.x*50)*0.2), c.g);
    // glow spilling from lava onto nearby rock
    float3 bl = GetBlur1(rsl.xy);
    col += float3(1, 0.3, 0.05)*bl.b*0.35*(1 - c.g);
    float erupt = max(q28, max(q29, q31));
    float3 smoke = float3(0.16, 0.05, 0.03)*(1 + 0.8*erupt);
    col = lerp(col, smoke, fog);
    float3 skyc = smoke*(1.2 - uv.y)*0.8 + float3(0.5, 0.1, 0.02)*erupt*saturate(1.2 - uv.y*1.5)*0.4;
    col = lerp(col, skyc, sky);
    // embers rising across the screen, thicker during eruptions
    float2 ep = float2(uv.x*texsize.x/texsize.y*28, uv.y*16 + time*(1.5 + erupt*2));
    float2 ec = floor(ep);
    float eh = frac(sin(dot(ec, float2(12.9898, 78.233)))*43758.5453);
    float2 eo = frac(ep) - 0.5 - (float2(frac(eh*13.1), frac(eh*7.3)) - 0.5)*0.6;
    col += float3(1, 0.45, 0.1)*step(0.93 - 0.08*erupt, eh)*saturate(1 - length(eo)*7)*(0.5 + erupt);
    ret = col;
""",

    ),
}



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

def build(name, w):
    src = SRC.read_text(encoding="utf-8", errors="replace")
    for a, b in CAMERA + w.get("camera", []):
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    lines, per_frame = [], 0
    for ln in src.splitlines():
        key = ln.split("=", 1)[0]
        if key.startswith(("warp_", "comp_")):
            continue  # martin's city map/shading is replaced below
        if key.startswith(("wavecode_", "shapecode_")) and key.endswith("_enabled"):
            ln = key + "=0"  # his shapes paint building heights into the map; ours is pure shader
        elif key == "fWaveAlpha":
            ln = "fWaveAlpha=0.000"
        elif key == "mv_a":
            ln = "mv_a=0.000"
        if key.startswith("per_frame_") and key[10:].isdigit():
            per_frame = max(per_frame, int(key[10:]))
        lines.append(ln)
    # extra per-frame lines go right after the last one so numbering stays contiguous
    extra = ["q26 = 0.8 + time*0.02;", "q27 = min(bass_att, 2);"] + w.get("frame", [])
    idx = max(i for i, ln in enumerate(lines) if ln.startswith(f"per_frame_{per_frame}="))
    for k, e in enumerate(extra, 1):
        lines.insert(idx + k, f"per_frame_{per_frame + k}={e}")
    for key, pre, body in (("warp", "sampler sampler_pw_noise_lq;", w["warp"]),
                           ("comp", COMP_PRE, COMP_HEAD + w["comp"])):
        code = wrap_noise(pre).split("\n") + ["", "shader_body", "{"] + wrap_noise(body.strip("\n")).split("\n") + ["}"]
        lines += [f"{key}_{i}=`{c}" for i, c in enumerate(code, 1)]
    hdr = [";" + "=" * 76,
           f"; {name}: {w['about']}",
           "; Built by tools/presets/make_worlds.py on martin's \"city lights v2\" engine: his",
           "; camera, tempo tracker and 3D relief projection are kept; the world map",
           "; (warp shader) and its lighting (comp shader) are new.",
           ";" + "=" * 76]
    out_path(name).write_text("\n".join(hdr + lines) + "\n")
    print("wrote", name)


if __name__ == "__main__":
    for name, w in WORLDS.items():
        build(name, w)
