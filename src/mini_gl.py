# mini_gl.py
#
# Copyright 2026 Cameron
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Mini visualizers drawn on the GPU (docs/mini-viz-gl-rewrite.md).

MiniGLCanvas is a Gtk.GLArea that sits under the window's DrawingArea:
the DrawingArea keeps input, the cursor and the text labels (redrawn
only when something changes), the GLArea draws the visualizer itself,
once per audio frame. Each supported kind is one fragment shader over a
full-window triangle, reading small textures: the per-bar levels and
holds, the spectrogram history ring, and 256-entry palette lookups
built from the same palette_color LUTs the Cairo drawing uses.

GL is called through ctypes, as projectm_view.py does for projectM.
"""

import ctypes
import math
import json
import os
from array import array
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk


GL_COLOR_BUFFER_BIT = 0x4000
GL_BLEND = 0x0BE2
GL_SCISSOR_TEST = 0x0C11
GL_ONE = 1
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_ZERO = 0
GL_TRIANGLES = 0x0004
GL_DEPTH_BUFFER_BIT = 0x0100
GL_DEPTH_TEST = 0x0B71
GL_LESS = 0x0201
GL_FRAMEBUFFER = 0x8D40
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_FRAMEBUFFER_COMPLETE = 0x8CD5
GL_DRAW_FRAMEBUFFER_BINDING = 0x8CA6
GL_FUNC_ADD = 0x8006
GL_MAX = 0x8008
GL_LINEAR = 0x2601
GL_TEXTURE_2D = 0x0DE1
GL_TEXTURE0 = 0x84C0
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_NEAREST = 0x2600
GL_CLAMP_TO_EDGE = 0x812F
GL_R32F = 0x822E
GL_RED = 0x1903
GL_RGBA = 0x1908
GL_RGBA8 = 0x8058
GL_FLOAT = 0x1406
GL_UNSIGNED_BYTE = 0x1401
GL_UNPACK_ALIGNMENT = 0x0CF5
GL_VIEWPORT = 0x0BA2
GL_FRAGMENT_SHADER = 0x8B30
GL_VERTEX_SHADER = 0x8B31
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82

_gl = None
_gl_error = None


def _load_gl():

    global _gl, _gl_error

    if _gl is not None or _gl_error is not None:
        return _gl

    try:
        gl = ctypes.CDLL("libGL.so.1")
    except OSError as error:
        _gl_error = str(error)
        return None

    c_uint, c_int, c_float, c_void_p = ctypes.c_uint, ctypes.c_int, ctypes.c_float, ctypes.c_void_p
    signatures = {
        "glClearColor": [c_float] * 4,
        "glClear": [c_uint],
        "glEnable": [c_uint],
        "glDisable": [c_uint],
        "glScissor": [c_int] * 4,
        "glBlendFuncSeparate": [c_uint] * 4,
        "glGetIntegerv": [c_uint, ctypes.POINTER(c_int)],
        "glGenVertexArrays": [c_int, ctypes.POINTER(c_uint)],
        "glDeleteVertexArrays": [c_int, ctypes.POINTER(c_uint)],
        "glBindVertexArray": [c_uint],
        "glGenTextures": [c_int, ctypes.POINTER(c_uint)],
        "glDeleteTextures": [c_int, ctypes.POINTER(c_uint)],
        "glBindTexture": [c_uint, c_uint],
        "glActiveTexture": [c_uint],
        "glTexParameteri": [c_uint, c_uint, c_int],
        "glPixelStorei": [c_uint, c_int],
        "glTexImage2D": [c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p],
        "glTexSubImage2D": [c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p],
        "glCreateShader": [c_uint],
        "glShaderSource": [c_uint, c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(c_int)],
        "glCompileShader": [c_uint],
        "glGetShaderiv": [c_uint, c_uint, ctypes.POINTER(c_int)],
        "glGetShaderInfoLog": [c_uint, c_int, ctypes.POINTER(c_int), ctypes.c_char_p],
        "glDeleteShader": [c_uint],
        "glCreateProgram": [],
        "glAttachShader": [c_uint, c_uint],
        "glLinkProgram": [c_uint],
        "glGetProgramiv": [c_uint, c_uint, ctypes.POINTER(c_int)],
        "glGetProgramInfoLog": [c_uint, c_int, ctypes.POINTER(c_int), ctypes.c_char_p],
        "glDeleteProgram": [c_uint],
        "glUseProgram": [c_uint],
        "glGetUniformLocation": [c_uint, ctypes.c_char_p],
        "glUniform1i": [c_int, c_int],
        "glUniform1f": [c_int, c_float],
        "glUniform2f": [c_int, c_float, c_float],
        "glUniform3f": [c_int, c_float, c_float, c_float],
        "glUniform4f": [c_int, c_float, c_float, c_float, c_float],
        "glDrawArrays": [c_uint, c_int, c_int],
        "glDepthFunc": [c_uint],
        "glGenFramebuffers": [c_int, ctypes.POINTER(c_uint)],
        "glDeleteFramebuffers": [c_int, ctypes.POINTER(c_uint)],
        "glBindFramebuffer": [c_uint, c_uint],
        "glFramebufferTexture2D": [c_uint, c_uint, c_uint, c_uint, c_int],
        "glCheckFramebufferStatus": [c_uint],
        "glBlendEquation": [c_uint],
        "glViewport": [c_int] * 4,
    }

    try:
        for name, argtypes in signatures.items():
            getattr(gl, name).argtypes = argtypes
    except AttributeError as error:
        _gl_error = str(error)
        return None

    gl.glCreateShader.restype = c_uint
    gl.glCreateProgram.restype = c_uint
    gl.glGetUniformLocation.restype = c_int
    gl.glCheckFramebufferStatus.restype = c_uint

    _gl = gl
    return gl


# Kinds with a GL renderer so far (phase 1 of the plan).
GL_KINDS = ("spectrum", "spectrogram", "waterfall", "oscilloscope", "xy", "vectorscope")

_renderer_choice = None


def mini_renderer():
    """"gl" or "cairo": MELANGE_MINI_RENDERER, else settings.json's
    hidden "mini_renderer" key, else "gl". Read once. Either way a
    window whose GL context fails draws with Cairo."""

    global _renderer_choice

    if _renderer_choice is None:
        choice = os.environ.get("MELANGE_MINI_RENDERER")
        if not choice:
            try:
                path = Path(GLib.get_user_config_dir()) / "melange" / "settings.json"
                choice = json.loads(path.read_text()).get("mini_renderer")
            except (OSError, ValueError, AttributeError):
                choice = None
        _renderer_choice = "cairo" if choice == "cairo" else "gl"

    return _renderer_choice


def wants_gl(kind):

    return kind in GL_KINDS and mini_renderer() == "gl" and _load_gl() is not None


# --- shaders ------------------------------------------------------------

VERTEX_SHADER = """
void main() {
    // One triangle that covers the whole viewport, no buffers needed.
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

# Shared by every kind's fragment shader: pixel position in the same
# logical (Cairo) coordinates the old drawing used - origin top-left,
# y down - plus the reflection pass, and helpers for antialiased boxes
# and palette lookups.
FRAGMENT_COMMON = """
uniform vec2 u_size;        // widget size, logical px
uniform float u_scale;      // device px per logical px
uniform float u_content_h;  // height the kind draws into (70% with Mirror)
uniform int u_reflect;      // 1 = the faded, flipped reflection pass
uniform sampler2D u_lut;    // 256 x rows palette lookups, RGBA8
out vec4 frag;

vec4 over(vec4 top, vec4 bottom) {
    return top + bottom * (1.0 - top.a);
}

// Coverage of the logical-px span [a, b] by the pixel centred on p.
float span(float p, float a, float b) {
    float half_px = 0.5 / u_scale;
    return clamp((min(p + half_px, b) - max(p - half_px, a)) * u_scale, 0.0, 1.0);
}

float box(vec2 p, vec2 lo, vec2 hi) {
    return span(p.x, lo.x, hi.x) * span(p.y, lo.y, hi.y);
}

vec3 lut(int row, float t) {
    int i = int(clamp(t, 0.0, 1.0) * 255.0 + 0.5);
    return texelFetch(u_lut, ivec2(i, row), 0).rgb;
}

vec4 content(vec2 p);

void main() {
    vec2 p = vec2(gl_FragCoord.x, u_size.y * u_scale - gl_FragCoord.y) / u_scale;
    float fade = 1.0;
    if (u_reflect == 1) {
        float reflection_h = max(1.0, u_size.y - u_content_h);
        fade = 0.4 * (1.0 - (p.y - u_content_h) / reflection_h);
        p.y = 2.0 * u_content_h - p.y;
    }
    frag = content(p) * fade;
}
"""

SPECTRUM_SHADER = """
uniform sampler2D u_levels;  // R32F, n x 2: row 0 levels, row 1 holds
uniform int u_bars;
uniform int u_style;         // 0 bars, 1 LED, 2 smooth
uniform int u_color_mode;    // 0 solid, 1 lengthwise palette, 2 vertical palette
uniform vec3 u_color;
uniform float u_margin;
uniform float u_gap;
uniform float u_bar_w;
uniform float u_height_scale;
uniform int u_peak_hold;
uniform vec4 u_hold_color;   // premultiplied later; alpha = fallback alpha
uniform int u_hold_base;     // 1 = hold takes the bar's own colour
uniform int u_segments;
uniform float u_seg_gap;
uniform float u_seg_h;
uniform int u_hold_style;    // 0 filled, 1 outline, 2 line
uniform float u_led_thickness;

float level_at(int i) { return texelFetch(u_levels, ivec2(i, 0), 0).r; }
float hold_at(int i) { return texelFetch(u_levels, ivec2(i, 1), 0).r; }

vec4 premul(vec3 c, float a) { return vec4(c * a, a); }

vec3 bar_color(int i, float vertical_t) {
    if (u_color_mode == 1) return lut(0, float(i) / float(max(1, u_bars - 1)));
    if (u_color_mode == 2) return lut(0, vertical_t);
    return u_color;
}

vec4 hold_paint(vec3 base) {
    vec3 c = u_hold_base == 1 ? base : u_hold_color.rgb;
    return premul(c, u_hold_color.a);
}

vec4 bars(vec2 p) {
    float bar_h = u_size.y * 0.0 + u_content_h - u_margin * 2.0;
    float pitch = u_bar_w + u_gap;
    int i = int(floor((p.x - u_margin) / pitch));
    vec4 result = vec4(0.0);
    // A pixel can straddle two bars when they're narrow: check both.
    for (int k = 0; k < 2; k++) {
        int j = i + k;
        if (j < 0 || j >= u_bars) continue;
        float x0 = u_margin + float(j) * pitch;
        float bottom = u_margin + bar_h;
        float filled = bar_h * min(level_at(j), 1.0) * u_height_scale;
        float cover = box(p, vec2(x0, bottom - filled), vec2(x0 + u_bar_w, bottom));
        float vt = (bottom - p.y) / max(bar_h, 1.0);
        vec4 c = premul(bar_color(j, vt), cover);
        if (u_peak_hold == 1) {
            float hold = min(hold_at(j), 1.0) * u_height_scale;
            float hold_y = u_margin + (bar_h - bar_h * min(hold_at(j), 1.0) * u_height_scale);
            float hc = box(p, vec2(x0, hold_y - 2.0), vec2(x0 + u_bar_w, hold_y));
            vec3 base = u_color_mode == 2 ? lut(0, min(hold, 1.0)) : bar_color(j, 0.0);
            c = over(hold_paint(base) * hc, c);
        }
        result = over(c, result);
    }
    return result;
}

vec4 led(vec2 p) {
    float bar_h = u_content_h - u_margin * 2.0;
    float pitch = u_bar_w + u_gap;
    float seg_pitch = u_seg_h + u_seg_gap;
    float bottom = u_margin + bar_h;
    int i = int(floor((p.x - u_margin) / pitch));
    int s = int(floor((bottom - p.y) / seg_pitch));
    vec4 result = vec4(0.0);
    for (int k = 0; k < 2; k++) {
        int j = i + k;
        if (j < 0 || j >= u_bars) continue;
        float x0 = u_margin + float(j) * pitch;
        float level = min(level_at(j), 1.0) * u_height_scale;
        int hold_s = -1;
        if (u_peak_hold == 1) {
            float hold = min(hold_at(j) * u_height_scale, 1.0);
            hold_s = min(u_segments - 1, int(hold * float(u_segments)));
        }
        for (int m = 0; m < 2; m++) {
            int t = s + m;
            if (t < 0 || t >= u_segments) continue;
            float seg_y = bottom - float(t + 1) * u_seg_h - float(t) * u_seg_gap;
            float cover = box(p, vec2(x0, seg_y), vec2(x0 + u_bar_w, seg_y + u_seg_h));
            if (cover <= 0.0) continue;
            float threshold = float(t + 1) / float(u_segments);
            vec3 color = u_color_mode == 1
                ? lut(0, float(j) / float(max(1, u_bars - 1)))
                : lut(1, threshold);
            bool lit = level >= threshold - 1.0 / float(u_segments);
            vec4 c;
            if (t == hold_s) {
                vec4 hp = hold_paint(color);
                vec4 dim = premul(color, 0.12) * cover;
                if (u_hold_style == 0) {
                    c = hp * cover;
                } else if (u_hold_style == 1) {
                    float outer = box(p, vec2(x0, seg_y), vec2(x0 + u_bar_w, seg_y + u_seg_h));
                    float inner = box(p, vec2(x0 + 1.5, seg_y + 1.5),
                                      vec2(x0 + u_bar_w - 1.5, seg_y + u_seg_h - 1.5));
                    c = over(hp * max(outer - inner, 0.0), dim);
                } else {
                    float line_h = max(1.0, u_seg_h * 0.18 * u_led_thickness);
                    float line_y = seg_y + (u_seg_h - line_h) / 2.0;
                    float lc = box(p, vec2(x0 + 1.5, line_y),
                                   vec2(x0 + 1.5 + max(1.0, u_bar_w - 3.0), line_y + line_h));
                    c = over(hp * lc, dim);
                }
            } else {
                c = premul(color, lit ? 1.0 : 0.12) * cover;
            }
            result = over(c, result);
        }
    }
    return result;
}

// The Catmull-Rom spline through the bar levels, as the Cairo version
// built it: one cubic Bezier per pair of points, end points doubled.
vec2 point_at(int i, float inner_w, float baseline, float bar_h) {
    i = clamp(i, 0, u_bars - 1);
    float x = u_margin + inner_w * float(i) / float(u_bars - 1);
    return vec2(x, baseline - bar_h * min(level_at(i), 1.0) * u_height_scale);
}

vec4 smooth_curve(vec2 p) {
    if (u_bars < 2) return vec4(0.0);
    float inner_w = u_size.x - u_margin * 2.0;
    float bar_h = u_content_h - u_margin * 2.0;
    float baseline = u_margin + bar_h;
    float dx = inner_w / float(u_bars - 1);
    float x_end = u_margin + inner_w;
    vec4 result = vec4(0.0);

    if (p.x >= u_margin - 2.0 && p.x <= x_end + 2.0) {
        int i = clamp(int(floor((p.x - u_margin) / dx)), 0, u_bars - 2);
        vec2 p0 = point_at(i - 1, inner_w, baseline, bar_h);
        vec2 p1 = point_at(i, inner_w, baseline, bar_h);
        vec2 p2 = point_at(i + 1, inner_w, baseline, bar_h);
        vec2 p3 = point_at(i + 2, inner_w, baseline, bar_h);
        if (i == 0) p0 = p1;
        if (i + 2 > u_bars - 1) p3 = p2;
        vec2 c1 = p1 + (p2 - p0) / 6.0;
        vec2 c2 = p2 - (p3 - p1) / 6.0;
        // Solve x(t) = p.x (monotone in x), then y(t) and the slope.
        float t = clamp((p.x - p1.x) / max(dx, 1e-4), 0.0, 1.0);
        for (int n = 0; n < 4; n++) {
            float u = 1.0 - t;
            float x = u*u*u*p1.x + 3.0*u*u*t*c1.x + 3.0*u*t*t*c2.x + t*t*t*p2.x;
            float dxdt = 3.0*u*u*(c1.x - p1.x) + 6.0*u*t*(c2.x - c1.x) + 3.0*t*t*(p2.x - c2.x);
            t = clamp(t - (x - p.x) / max(dxdt, 1e-4), 0.0, 1.0);
        }
        float u = 1.0 - t;
        float y = u*u*u*p1.y + 3.0*u*u*t*c1.y + 3.0*u*t*t*c2.y + t*t*t*p2.y;
        float dxdt = 3.0*u*u*(c1.x - p1.x) + 6.0*u*t*(c2.x - c1.x) + 3.0*t*t*(p2.x - c2.x);
        float dydt = 3.0*u*u*(c1.y - p1.y) + 6.0*u*t*(c2.y - c1.y) + 3.0*t*t*(p2.y - c2.y);
        float slope = dydt / max(dxdt, 1e-4);
        float dist = (p.y - y) / sqrt(1.0 + slope * slope);   // + below the curve

        float inside_x = span(p.x, u_margin, x_end);
        float fill = clamp(dist * u_scale + 0.5, 0.0, 1.0) * span(p.y, -1e6, baseline) * inside_x;
        vec4 fill_color;
        if (u_color_mode == 2) fill_color = premul(lut(0, (baseline - p.y) / max(bar_h, 1.0)), 0.85 / 0.85);
        else if (u_color_mode == 1) fill_color = premul(lut(0, (p.x - u_margin) / max(inner_w, 1.0)), 1.0);
        else fill_color = premul(u_color, 0.85);
        result = fill_color * fill;

        // 1.2 px outline: the curve, both end verticals, the baseline.
        float w = 0.6;
        float line = span(dist, -w, w) * inside_x * step(p.y, baseline + w);
        line = max(line, span(p.y, baseline - w, baseline + w) * inside_x);
        float first_y = point_at(0, inner_w, baseline, bar_h).y;
        float last_y = point_at(u_bars - 1, inner_w, baseline, bar_h).y;
        line = max(line, span(p.x, u_margin - w, u_margin + w) * span(p.y, first_y, baseline + w));
        line = max(line, span(p.x, x_end - w, x_end + w) * span(p.y, last_y, baseline + w));
        result = over(vec4(1.0, 1.0, 1.0, 1.0) * 0.3 * line, result);
    }

    if (u_peak_hold == 1) {
        int i = int(floor((p.x - u_margin) / dx + 0.5));
        for (int k = -1; k <= 1; k++) {
            int j = i + k;
            if (j < 0 || j >= u_bars) continue;
            float x = u_margin + inner_w * float(j) / float(u_bars - 1);
            float hold = min(hold_at(j), 1.0);
            float y = baseline - bar_h * hold * u_height_scale;
            float hc = box(p, vec2(x - 3.0, y - 1.0), vec2(x + 3.0, y + 1.0));
            vec3 base = u_color_mode == 2 ? lut(0, min(hold * u_height_scale, 1.0))
                : (u_color_mode == 1 ? lut(0, float(j) / float(max(1, u_bars - 1))) : u_color);
            result = over(hold_paint(base) * hc, result);
        }
    }
    return result;
}

vec4 content(vec2 p) {
    if (p.y < 0.0 || p.y > u_content_h) return vec4(0.0);
    if (u_style == 1) return led(p);
    if (u_style == 2) return smooth_curve(p);
    return bars(p);
}
"""

SPECTROGRAM_SHADER = """
uniform sampler2D u_history;  // R32F, columns x bins ring
uniform int u_columns;
uniform int u_bins;
uniform int u_newest;         // slot of the newest column
uniform int u_filled;         // columns written so far (<= u_columns)
uniform float u_ceiling;
uniform int u_vertical;

vec4 content(vec2 p) {
    float w = u_size.x;
    float h = u_content_h;
    if (p.y < 0.0 || p.y > h) return vec4(0.0);
    int column;
    int bin;
    if (u_vertical == 1) {
        column = int(floor((h - p.y) / (h / float(u_columns))));
        bin = u_bins - 1 - int(floor((w - p.x) / (w / float(u_bins))));
    } else {
        column = int(floor(p.x / (w / float(u_columns))));
        bin = u_bins - 1 - int(floor(p.y / (h / float(u_bins))));
    }
    column = clamp(column, 0, u_columns - 1);
    bin = clamp(bin, 0, u_bins - 1);
    int age = u_columns - 1 - column;
    if (age >= u_filled) return vec4(0.0);
    int slot = (u_newest - age + u_columns * 2) % u_columns;
    float level = texelFetch(u_history, ivec2(slot, bin), 0).r;
    // Quantized to 256 steps, as the Cairo version's pixel table was.
    vec3 c = lut(0, clamp(level / u_ceiling, 0.0, 1.0));
    return vec4(c, 1.0);
}
"""


class _Program:

    def __init__(self, gl, use_es, fragment_body, vertex=VERTEX_SHADER, common=FRAGMENT_COMMON):

        header = "#version 300 es\nprecision highp float;\nprecision highp int;\n" if use_es \
            else "#version 330 core\n"
        vs = self._compile(gl, GL_VERTEX_SHADER, header + vertex)
        fs = self._compile(gl, GL_FRAGMENT_SHADER, header + common + fragment_body)

        program = gl.glCreateProgram()
        gl.glAttachShader(program, vs)
        gl.glAttachShader(program, fs)
        gl.glLinkProgram(program)
        gl.glDeleteShader(vs)
        gl.glDeleteShader(fs)

        status = ctypes.c_int()
        gl.glGetProgramiv(program, GL_LINK_STATUS, ctypes.byref(status))
        if not status.value:
            log = ctypes.create_string_buffer(4096)
            gl.glGetProgramInfoLog(program, 4096, None, log)
            gl.glDeleteProgram(program)
            raise RuntimeError("link failed: " + log.value.decode(errors="replace"))

        self.gl = gl
        self.id = program
        self.locations = {}

    @staticmethod
    def _compile(gl, kind, source):

        shader = gl.glCreateShader(kind)
        text = ctypes.c_char_p(source.encode())
        gl.glShaderSource(shader, 1, ctypes.byref(text), None)
        gl.glCompileShader(shader)

        status = ctypes.c_int()
        gl.glGetShaderiv(shader, GL_COMPILE_STATUS, ctypes.byref(status))
        if not status.value:
            log = ctypes.create_string_buffer(4096)
            gl.glGetShaderInfoLog(shader, 4096, None, log)
            gl.glDeleteShader(shader)
            raise RuntimeError("compile failed: " + log.value.decode(errors="replace"))

        return shader

    def loc(self, name):

        location = self.locations.get(name)
        if location is None:
            location = self.gl.glGetUniformLocation(self.id, name.encode())
            self.locations[name] = location
        return location

    def set(self, name, *values):
        """Float uniform(s): every value is sent as a float."""

        location = self.loc(name)
        if location < 0:
            return
        values = [float(v) for v in values]
        gl = self.gl
        if len(values) == 1:
            gl.glUniform1f(location, *values)
        elif len(values) == 2:
            gl.glUniform2f(location, *values)
        elif len(values) == 3:
            gl.glUniform3f(location, *values)
        else:
            gl.glUniform4f(location, *values)

    def set_int(self, name, value):
        """int / bool / sampler uniform."""

        location = self.loc(name)
        if location >= 0:
            self.gl.glUniform1i(location, int(value))

    def delete(self):

        self.gl.glDeleteProgram(self.id)


class _Texture:
    """A nearest-sampled 2D texture, reallocated when its size changes."""

    def __init__(self, gl, internal, fmt, kind):

        self.gl = gl
        self.internal, self.fmt, self.kind = internal, fmt, kind
        tex = ctypes.c_uint()
        gl.glGenTextures(1, ctypes.byref(tex))
        self.id = tex.value
        self.size = None
        gl.glBindTexture(GL_TEXTURE_2D, self.id)
        for pname, value in (
            (GL_TEXTURE_MIN_FILTER, GL_NEAREST), (GL_TEXTURE_MAG_FILTER, GL_NEAREST),
            (GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE), (GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE),
        ):
            gl.glTexParameteri(GL_TEXTURE_2D, pname, value)

    def upload(self, width, height, data):

        gl = self.gl
        gl.glBindTexture(GL_TEXTURE_2D, self.id)
        pointer = _pointer(data)
        if self.size != (width, height):
            gl.glTexImage2D(GL_TEXTURE_2D, 0, self.internal, width, height, 0, self.fmt, self.kind, pointer)
            self.size = (width, height)
        else:
            gl.glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, width, height, self.fmt, self.kind, pointer)

    def upload_region(self, x, y, width, height, data):

        self.gl.glBindTexture(GL_TEXTURE_2D, self.id)
        self.gl.glTexSubImage2D(GL_TEXTURE_2D, 0, x, y, width, height, self.fmt, self.kind, _pointer(data))

    def bind(self, unit):

        self.gl.glActiveTexture(GL_TEXTURE0 + unit)
        self.gl.glBindTexture(GL_TEXTURE_2D, self.id)

    def delete(self):

        tex = ctypes.c_uint(self.id)
        self.gl.glDeleteTextures(1, ctypes.byref(tex))


class _Target:
    """An offscreen RGBA8 colour buffer, resized to the frame on use."""

    def __init__(self, gl):

        self.gl = gl
        self.texture = _Texture(gl, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE)
        fbo = ctypes.c_uint()
        gl.glGenFramebuffers(1, ctypes.byref(fbo))
        self.fbo = fbo.value
        self.size = None
        self.fresh = False      # (re)allocated by the last begin()

    def begin(self, width, height, clear=True):
        """Draw into it (returns the framebuffer to go back to)."""

        gl = self.gl
        previous = ctypes.c_int()
        gl.glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, ctypes.byref(previous))
        if self.size != (width, height):
            self.texture.upload(width, height, None)
            gl.glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
            gl.glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, self.texture.id, 0)
            if gl.glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE:
                gl.glBindFramebuffer(GL_FRAMEBUFFER, previous.value)
                raise RuntimeError("offscreen framebuffer incomplete")
            self.size = (width, height)
            clear = True
            self.fresh = True
        else:
            self.fresh = False
        gl.glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
        gl.glViewport(0, 0, width, height)
        if clear:
            gl.glClearColor(0.0, 0.0, 0.0, 0.0)
            gl.glClear(GL_COLOR_BUFFER_BIT)
        return previous.value

    def end(self, previous):

        gl = self.gl
        gl.glBindFramebuffer(GL_FRAMEBUFFER, previous)
        gl.glViewport(0, 0, *self.size)

    def delete(self):

        fbo = ctypes.c_uint(self.fbo)
        self.gl.glDeleteFramebuffers(1, ctypes.byref(fbo))
        self.texture.delete()


def _pointer(data):

    if data is None:
        return None
    if isinstance(data, (bytes, bytearray)):
        data = bytearray(data) if isinstance(data, bytes) else data
        return ctypes.cast((ctypes.c_char * len(data)).from_buffer(data), ctypes.c_void_p)
    address, _length = data.buffer_info()
    return ctypes.c_void_p(address)


def _floats(values, length):

    data = array("f", values)
    if len(data) < length:
        data.extend([0.0] * (length - len(data)))
    return data


# --- per-kind renderers -------------------------------------------------

class _Renderer:
    """One kind's GL drawing: built when the context is realized,
    freed on unrealize. render() draws one pass; the canvas calls it
    once, or twice with Mirror Reflection."""

    # Needs a depth buffer (the canvas asks for one before realize).
    DEPTH = False

    def __init__(self, gl, use_es, shader, **program_args):

        self.gl = gl
        self.program = _Program(gl, use_es, shader, **program_args)
        self.lut = _Texture(gl, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE)
        self.lut_key = None

    def upload_lut(self, key, rows):
        """rows: lists of 256 (r, g, b) in 0..1. Re-uploaded only when
        key (palette, Match/Reverse signature, colours...) changes."""

        if key == self.lut_key:
            return
        data = bytearray()
        for row in rows:
            for r, g, b in row:
                data += bytes((
                    int(max(0.0, min(1.0, r)) * 255 + 0.5),
                    int(max(0.0, min(1.0, g)) * 255 + 0.5),
                    int(max(0.0, min(1.0, b)) * 255 + 0.5), 255,
                ))
        self.lut.upload(256, len(rows), data)
        self.lut_key = key

    def delete(self):

        self.program.delete()
        self.lut.delete()


class SpectrumRenderer(_Renderer):

    STYLES = {"bars": 0, "led": 1, "smooth": 2}

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, SPECTRUM_SHADER)
        self.levels = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)

    def prepare(self, win, width, height):
        """Per frame, before the passes: levels, palettes, uniforms."""

        win.update_spectrum_levels()

        bars = max(1, win.num_bars)
        holds = win.spectrum_bar_holds if win.peak_hold else []
        self.levels.upload(bars, 2, _floats(list(win.bar_levels[:bars]) + [0.0] * (bars - len(win.bar_levels[:bars])) + list(holds[:bars]), bars * 2))

        rainbow = win.color_mode not in ("solid", "classic")
        style = self.STYLES.get(win.spectrum_style, 0)

        if not rainbow:
            color_mode = 0
        elif style == 1:
            color_mode = 1 if win.spectrum_gradient_direction == "lengthwise" else 2
        else:
            color_mode = 2 if win.spectrum_gradient_direction == "vertical" else 1

        zones = (win.spectrum_yellow_zone, win.spectrum_red_zone)
        key = (
            win.color_mode, win.reverse_colors, win.color_sync, win.color_signature,
            _main_version(), zones, _rgb(win.color),
        )
        if key != self.lut_key:
            self.upload_lut(key, [
                [win.mode_color(i / 255) if rainbow else _rgb(win.color) for i in range(256)],
                [win.meter_color(i / 255, zones) for i in range(256)],
            ])

        fallback = {0: 1.0, 1: 0.9, 2: 0.8}[style]
        tint = win.peak_hold_tint
        if tint in ("custom", "main", "white"):
            hold = win.peak_hold_draw_color(fallback)
            hold_base = 0
        else:
            hold = (0.0, 0.0, 0.0, fallback)
            hold_base = 1

        if style == 2:
            margin = win.spectrum_bar_layout(width, bars)[0]
            gap = bar_w = 0.0
        else:
            margin, gap, bar_w = win.spectrum_bar_layout(width, bars)

        content_h = height * 0.7 if win.mirror_reflection else height
        bar_h = content_h - margin * 2
        segments = max(2, win.spectrum_led_segments)
        seg_gap = min(3, bar_h / segments / 4)
        seg_h = (bar_h - seg_gap * (segments - 1)) / segments

        p = self.program
        self.gl.glUseProgram(p.id)
        self.levels.bind(1)
        p.set_int("u_levels", 1)
        p.set_int("u_bars", bars)
        p.set_int("u_style", style)
        p.set_int("u_color_mode", color_mode)
        p.set("u_color", *_rgb(win.color))
        p.set("u_margin", margin)
        p.set("u_gap", gap)
        p.set("u_bar_w", bar_w)
        p.set("u_height_scale", win.spectrum_height_scale)
        p.set_int("u_peak_hold", 1 if win.peak_hold else 0)
        p.set("u_hold_color", *hold)
        p.set_int("u_hold_base", hold_base)
        p.set_int("u_segments", segments)
        p.set("u_seg_gap", seg_gap)
        p.set("u_seg_h", seg_h)
        p.set_int("u_hold_style", {"filled": 0, "outline": 1}.get(win.peak_hold_style, 2))
        p.set("u_led_thickness", getattr(win, "spectrum_led_thickness", 1.0))

    def delete(self):

        super().delete()
        self.levels.delete()


class SpectrogramRenderer(_Renderer):

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, SPECTROGRAM_SHADER)
        self.history = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)
        self.bins = None
        self.written = 0     # spectrogram_append_count already uploaded

    def prepare(self, win, width, height):

        from melange.aux_window import SPECTROGRAM_COLUMNS

        win.update_spectrogram_columns()

        columns = SPECTROGRAM_COLUMNS
        bins = max(1, win.num_bars)
        count = win.spectrogram_append_count
        history = win.spectrogram_columns

        if bins != self.bins:
            # (Re)fill the ring from the history the window keeps: slot
            # of append number k is k % columns.
            self.history.upload(columns, bins, _floats([], columns * bins))
            self.bins = bins
            self.written = count - len(history)

        new = count - self.written
        if new > 0:
            recent = list(history)[-min(new, columns):]
            first = count - len(recent)
            for offset, levels in enumerate(recent):
                slot = (first + offset) % columns
                self.history.upload_region(slot, 0, 1, bins, _floats(levels[:bins], bins))
            self.written = count

        key = ("spectrogram",) + tuple(win.spectrogram_color_key())
        if key != self.lut_key:
            self.upload_lut(key, [[
                win.spectrogram_lut_color(i / 255) for i in range(256)
            ]])

        p = self.program
        self.gl.glUseProgram(p.id)
        self.history.bind(1)
        p.set_int("u_history", 1)
        p.set_int("u_columns", columns)
        p.set_int("u_bins", bins)
        p.set_int("u_newest", (count - 1) % columns if count else 0)
        p.set_int("u_filled", min(len(history), columns, count))
        p.set("u_ceiling", max(0.05, win.spectrogram_color_ceiling))
        p.set_int("u_vertical", 1 if win.spectrogram_vertical else 0)

    def delete(self):

        super().delete()
        self.history.delete()


# Waterfall: a (rows - 1) x (bins - 1) grid of flat-coloured quads, two
# triangles each, generated from gl_VertexID - no vertex buffers. The
# heights come from a rows x bins texture; the projection is the same
# oblique one as project_3d_point (no perspective), and the depth
# buffer replaces the Cairo version's back-to-front quad sort.
WATERFALL_VERTEX = """
uniform sampler2D u_rows;   // R32F, bins x rows, row 0 oldest
uniform int u_row_count;
uniform int u_bins;
uniform vec2 u_size;        // logical px
uniform vec3 u_view;        // cx, cy, scale (logical px)
uniform vec4 u_trig;        // cos a, sin a, cos e, sin e
uniform float u_height;     // waterfall_height_scale
flat out float v_level;
out vec2 v_uv;

float level_at(int row, int bin) {
    return texelFetch(u_rows, ivec2(bin, row), 0).r;
}

void main() {
    int cells_x = u_bins - 1;
    int cell = gl_VertexID / 6;
    int corner = gl_VertexID - cell * 6;
    int row = cell / cells_x;
    int bin = cell - row * cells_x;
    // Two triangles: (0,0) (1,0) (1,1) and (0,0) (1,1) (0,1).
    ivec2 offsets[6] = ivec2[6](ivec2(0, 0), ivec2(1, 0), ivec2(1, 1),
                                ivec2(0, 0), ivec2(1, 1), ivec2(0, 1));
    ivec2 o = offsets[corner];
    v_uv = vec2(o);
    v_level = level_at(row, bin);   // the cell's own colour, as before

    float x = float(bin + o.x) / float(cells_x) * 2.0 - 1.0;
    float y = float(row + o.y) / float(u_row_count - 1) * 2.0 - 1.0;
    float z = level_at(row + o.y, bin + o.x) * u_height;

    float rx = x * u_trig.x - y * u_trig.y;
    float ry = x * u_trig.y + y * u_trig.x;
    float depth = ry * u_trig.z - z * u_trig.w;
    float rz = ry * u_trig.w + z * u_trig.z;
    vec2 screen = vec2(u_view.x + rx * u_view.z, u_view.y - rz * u_view.z);

    // Larger depth is nearer the camera (it was drawn last).
    gl_Position = vec4(screen.x / u_size.x * 2.0 - 1.0,
                       1.0 - screen.y / u_size.y * 2.0,
                       clamp(-depth / (2.0 + u_height), -1.0, 1.0), 1.0);
}
"""

WATERFALL_SHADER = """
uniform sampler2D u_lut;
uniform float u_ceiling;
uniform int u_textured;
flat in float v_level;
in vec2 v_uv;
out vec4 frag;

void main() {
    float t = clamp(v_level / u_ceiling, 0.0, 1.0);
    int i = int(t * 255.0 + 0.5);
    vec3 c = texelFetch(u_lut, ivec2(i, 0), 0).rgb;
    if (u_textured == 1) {
        // The 1 px dark cell outline, on the cell's own edges.
        vec2 e = min(v_uv, 1.0 - v_uv) / max(fwidth(v_uv), vec2(1e-6));
        if (min(e.x, e.y) < 0.5) c *= 0.65;
    }
    frag = vec4(c, 1.0);
}
"""


class WaterfallRenderer(_Renderer):

    DEPTH = True

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, WATERFALL_SHADER, vertex=WATERFALL_VERTEX, common="")
        self.rows = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)
        self.uploaded = None    # (append count, bins) last uploaded
        self.row_count = 0
        self.bins = 0
        self.view = None        # (cx, cy, scale, azimuth, elevation) last drawn

    def prepare(self, win, width, height):

        win.auto_rotate_step()
        win.update_waterfall_rows()

        rows = win.waterfall_rows
        state = (win.waterfall_append_count, len(rows[-1]) if rows else 0)
        if rows and state != self.uploaded:
            bins = state[1]
            data = array("f")
            for levels in rows:
                data.extend(_floats(levels[:bins], bins))
            self.rows.upload(bins, len(rows), data)
            self.uploaded = state
            self.row_count, self.bins = len(rows), bins

        key = ("waterfall",) + tuple(win.waterfall_color_key())
        if key != self.lut_key:
            self.upload_lut(key, [[win.waterfall_lut_color(i / 255) for i in range(256)]])

        azimuth, elevation = win.waterfall_azimuth, win.waterfall_elevation
        cx, cy, scale = win.fit_3d_view(
            width, height, win.waterfall_height_scale, azimuth, elevation, win.waterfall_zoom
        )
        view = (cx, cy, scale, azimuth, elevation)
        if view != self.view and win.waterfall_show_axes and self.view is not None:
            # The axes are drawn by the Cairo layer: move them too.
            win.queue_axes_redraw()
        self.view = view

        p = self.program
        self.gl.glUseProgram(p.id)
        self.rows.bind(1)
        p.set_int("u_rows", 1)
        p.set_int("u_row_count", self.row_count)
        p.set_int("u_bins", self.bins)
        p.set("u_size", width, height)
        p.set("u_view", cx, cy, scale)
        p.set("u_trig", math.cos(azimuth), math.sin(azimuth), math.cos(elevation), math.sin(elevation))
        p.set("u_height", win.waterfall_height_scale)
        p.set("u_ceiling", max(0.05, win.waterfall_color_ceiling))
        p.set_int("u_textured", 1 if win.waterfall_textured else 0)

    def draw(self, canvas, width, height, scale):

        if self.row_count < 2 or self.bins < 2:
            return
        gl = self.gl
        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthFunc(GL_LESS)
        gl.glDrawArrays(GL_TRIANGLES, 0, (self.row_count - 1) * (self.bins - 1) * 6)
        gl.glDisable(GL_DEPTH_TEST)

    def delete(self):

        super().delete()
        self.rows.delete()


# Oscilloscope: two panels (a faint fill and a centre line) drawn by
# one full-window pass, then the traces: one quad per pair of
# neighbouring samples, built in the vertex shader from a samples
# texture. The fragment shader antialiases by distance to the segment,
# which also rounds the joins.
SCOPE_PANELS_SHADER = """
uniform vec4 u_cell0;       // x, y, w, h of the L panel
uniform vec4 u_cell1;
uniform vec4 u_axis;        // centre-line colour, straight alpha

vec4 panel(vec2 p, vec4 cell) {
    float fill = box(p, cell.xy, cell.xy + cell.zw) * 0.06;
    float cy = cell.y + cell.w * 0.5;
    float axis = box(p, vec2(cell.x, cy - 1.0), vec2(cell.x + cell.z, cy + 1.0)) * u_axis.a;
    return over(vec4(u_axis.rgb * axis, axis), vec4(vec3(fill), fill));
}

vec4 content(vec2 p) {
    return over(panel(p, u_cell1), panel(p, u_cell0));
}
"""

SCOPE_TRACE_VERTEX = """
uniform sampler2D u_samples;  // R32F, columns x 2 (row 0 L, row 1 R)
uniform int u_count;          // samples per trace
uniform vec2 u_size;
uniform vec4 u_cell0;
uniform vec4 u_cell1;
uniform float u_half_width;   // logical px
uniform float u_scale;
uniform int u_color_mode;     // 0 solid, 1 along the trace, 2 by amplitude
flat out vec2 v_a;
flat out vec2 v_b;
flat out float v_level;
out vec2 v_p;

const float STEPS = 64.0;     // RAINBOW_RUN_STEPS

vec2 point(vec4 cell, int i, float s) {
    return vec2(cell.x + float(i) / float(u_count - 1) * cell.z,
                cell.y + cell.w * 0.5 - s * (cell.w * 0.45));
}

void main() {
    int segments = u_count - 1;
    int id = gl_VertexID / 6;
    int corner = gl_VertexID - id * 6;
    int row = id / segments;
    int i = id - row * segments + 1;          // the segment (i - 1, i)
    vec4 cell = row == 0 ? u_cell0 : u_cell1;
    float s0 = texelFetch(u_samples, ivec2(i - 1, row), 0).r;
    float s1 = texelFetch(u_samples, ivec2(i, row), 0).r;
    v_a = point(cell, i - 1, s0);
    v_b = point(cell, i, s1);

    // As the Cairo version: a segment takes the colour of its end point.
    if (u_color_mode == 1) {
        v_level = float(i * int(STEPS) / max(1, segments)) / STEPS;
    } else {
        v_level = min(STEPS, floor(min(abs(s1), 1.0) * STEPS)) / STEPS;
    }

    float r = u_half_width + 1.0 / u_scale;
    vec2 d = v_b - v_a;
    float len = length(d);
    vec2 t = len > 1e-4 ? d / len : vec2(1.0, 0.0);
    vec2 n = vec2(-t.y, t.x);
    vec2 corners[6] = vec2[6](vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(1.0, 1.0),
                              vec2(-1.0, -1.0), vec2(1.0, 1.0), vec2(-1.0, 1.0));
    vec2 c = corners[corner];
    vec2 p = (c.x < 0.0 ? v_a - t * r : v_b + t * r) + n * (c.y * r);
    v_p = p;
    gl_Position = vec4(p.x / u_size.x * 2.0 - 1.0, 1.0 - p.y / u_size.y * 2.0, 0.0, 1.0);
}
"""

SCOPE_TRACE_SHADER = """
uniform sampler2D u_lut;
uniform int u_color_mode;
uniform vec3 u_color;
uniform float u_half_width;
uniform float u_scale;
flat in vec2 v_a;
flat in vec2 v_b;
flat in float v_level;
in vec2 v_p;
out vec4 frag;

void main() {
    vec2 ab = v_b - v_a;
    float h = clamp(dot(v_p - v_a, ab) / max(dot(ab, ab), 1e-6), 0.0, 1.0);
    float dist = length(v_p - v_a - ab * h);
    float coverage = clamp((u_half_width - dist) * u_scale + 0.5, 0.0, 1.0);
    if (coverage <= 0.0) discard;
    vec3 c = u_color;
    if (u_color_mode != 0) {
        int i = int(clamp(v_level, 0.0, 1.0) * 255.0 + 0.5);
        c = texelFetch(u_lut, ivec2(i, 0), 0).rgb;
    }
    frag = vec4(c * coverage, coverage);
}
"""


class OscilloscopeRenderer(_Renderer):

    COLUMNS = 2048          # the Time Base maximum

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, SCOPE_TRACE_SHADER, vertex=SCOPE_TRACE_VERTEX, common="")
        self.panels = _Program(gl, use_es, SCOPE_PANELS_SHADER)
        self.samples = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)
        self.samples.upload(self.COLUMNS, 2, _floats([], self.COLUMNS * 2))
        self.count = 0
        self.cells = None

    def trace(self, win, samples):
        """The samples the Cairo version would plot: Time Base of them,
        from the trigger point when Trigger is on."""

        n = len(samples)
        count = min(win.scope_time_base, n, self.COLUMNS)
        if count < 2:
            return []
        start = win.find_scope_trigger_index(samples, count) if win.scope_trigger else n - count
        return samples[start:start + count]

    def prepare(self, win, width, height):

        left = self.trace(win, list(win.scope_left))
        right = self.trace(win, list(win.scope_right))
        count = min(len(left), len(right))
        if count >= 2:
            self.samples.upload_region(0, 0, count, 1, _floats(left[:count], count))
            self.samples.upload_region(0, 1, count, 1, _floats(right[:count], count))
        self.count = count

        solid = win.color_mode in ("solid", "classic")
        mode = 0 if solid else (2 if win.scope_gradient_direction == "vertical" else 1)
        if not solid:
            key = ("scope", win.color_mode, win.reverse_colors, win.color_signature, _main_version())
            if key != self.lut_key:
                self.upload_lut(key, [[win.mode_color(i / 255) for i in range(256)]])

        margin = 10
        cell_h = (height - margin * 3) / 2
        cell0 = (margin, margin, width - margin * 2, cell_h)
        cell1 = (margin, margin * 2 + cell_h, width - margin * 2, cell_h)
        self.cells = (cell0, cell1)

        p = self.program
        self.gl.glUseProgram(p.id)
        self.samples.bind(1)
        p.set_int("u_samples", 1)
        p.set_int("u_count", count)
        p.set("u_size", width, height)
        p.set("u_cell0", *cell0)
        p.set("u_cell1", *cell1)
        p.set("u_half_width", win.scope_line_width / 2)
        p.set_int("u_color_mode", mode)
        p.set("u_color", win.color.red, win.color.green, win.color.blue)
        self.axis = win.canvas_foreground_rgba(0.15)

    def draw(self, canvas, width, height, scale):

        gl = self.gl
        gl.glEnable(GL_BLEND)
        gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)

        panels = self.panels
        gl.glUseProgram(panels.id)
        panels.set("u_size", width, height)
        panels.set("u_scale", scale)
        panels.set("u_content_h", height)
        panels.set_int("u_reflect", 0)
        panels.set_int("u_lut", 0)
        panels.set("u_cell0", *self.cells[0])
        panels.set("u_cell1", *self.cells[1])
        panels.set("u_axis", *self.axis)
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)

        if self.count >= 2:
            p = self.program
            gl.glUseProgram(p.id)
            p.set("u_scale", scale)
            gl.glDrawArrays(GL_TRIANGLES, 0, 2 * (self.count - 1) * 6)

        gl.glDisable(GL_BLEND)

    def delete(self):

        super().delete()
        self.panels.delete()
        self.samples.delete()


# X-Y Scope: a crosshair (with labels on) in one full-window pass; the
# trace (straight, or Catmull-Rom curves tessellated in the vertex
# shader) drawn as antialiased segment quads into an offscreen buffer
# with MAX blending - Cairo stroked it as one path, so where it crosses
# itself it doesn't get brighter - then laid over at 85%.
XY_AXES_SHADER = """
uniform vec4 u_box;         // x, y, w, h of the (letterboxed) square
uniform vec4 u_axis;        // straight alpha

vec4 content(vec2 p) {
    vec2 c = u_box.xy + u_box.zw * 0.5;
    float v = box(p, vec2(c.x - 0.5, u_box.y), vec2(c.x + 0.5, u_box.y + u_box.w));
    float h = box(p, vec2(u_box.x, c.y - 0.5), vec2(u_box.x + u_box.z, c.y + 0.5));
    float a = max(v, h) * u_axis.a;
    return vec4(u_axis.rgb * a, a);
}
"""

XY_TRACE_VERTEX = """
uniform sampler2D u_samples;  // R32F, n x 2 (row 0 L, row 1 R)
uniform int u_count;
uniform int u_curved;
uniform int u_sub;            // sub-segments per curve segment
uniform int u_gonio;
uniform vec2 u_size;
uniform vec4 u_view;          // cx, cy, scale x, scale y
uniform float u_half_width;
uniform float u_scale;
flat out vec2 v_a;
flat out vec2 v_b;
flat out float v_level;
out vec2 v_p;

const float STEPS = 64.0;

vec2 pt(int i) {
    i = clamp(i, 0, u_count - 1);
    float l = texelFetch(u_samples, ivec2(i, 0), 0).r;
    float r = texelFetch(u_samples, ivec2(i, 1), 0).r;
    if (u_gonio == 1) {
        float k = 0.70710678;
        return vec2(u_view.x + (l - r) * k * u_view.z, u_view.y - (l + r) * k * u_view.w);
    }
    return vec2(u_view.x + l * u_view.z, u_view.y - r * u_view.w);
}

vec2 bezier(vec2 p1, vec2 c1, vec2 c2, vec2 p2, float t) {
    float u = 1.0 - t;
    return u * u * u * p1 + 3.0 * u * u * t * c1 + 3.0 * u * t * t * c2 + t * t * t * p2;
}

void main() {
    int quad = gl_VertexID / 6;
    int corner = gl_VertexID - quad * 6;
    int seg = quad / u_sub;
    int sub = quad - seg * u_sub;
    vec2 p1 = pt(seg);
    vec2 p2 = pt(seg + 1);
    float t0 = float(sub) / float(u_sub);
    float t1 = float(sub + 1) / float(u_sub);
    if (u_curved == 1 && u_count > 2) {
        vec2 p0 = pt(seg - 1);
        vec2 p3 = pt(seg + 2);
        vec2 c1 = p1 + (p2 - p0) / 6.0;
        vec2 c2 = p2 - (p3 - p1) / 6.0;
        v_a = bezier(p1, c1, c2, p2, t0);
        v_b = bezier(p1, c1, c2, p2, t1);
        v_level = float(seg * int(STEPS) / max(1, u_count - 2)) / STEPS;
    } else {
        v_a = mix(p1, p2, t0);
        v_b = mix(p1, p2, t1);
        v_level = float((seg + 1) * int(STEPS) / max(1, u_count - 1)) / STEPS;
    }

    float r = u_half_width + 1.0 / u_scale;
    vec2 d = v_b - v_a;
    float len = length(d);
    vec2 t = len > 1e-4 ? d / len : vec2(1.0, 0.0);
    vec2 n = vec2(-t.y, t.x);
    vec2 corners[6] = vec2[6](vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(1.0, 1.0),
                              vec2(-1.0, -1.0), vec2(1.0, 1.0), vec2(-1.0, 1.0));
    vec2 c = corners[corner];
    vec2 p = (c.x < 0.0 ? v_a - t * r : v_b + t * r) + n * (c.y * r);
    v_p = p;
    gl_Position = vec4(p.x / u_size.x * 2.0 - 1.0, 1.0 - p.y / u_size.y * 2.0, 0.0, 1.0);
}
"""

# The same segment fragment shader as the Oscilloscope's.
XY_TRACE_SHADER = SCOPE_TRACE_SHADER

COMPOSITE_SHADER = """
uniform sampler2D u_layer;
uniform float u_opacity;

vec4 content(vec2 p) {
    return texelFetch(u_layer, ivec2(gl_FragCoord.xy), 0) * u_opacity;
}
"""


class XYRenderer(_Renderer):

    COLUMNS = 4096
    CURVE_STEPS = 6

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, XY_TRACE_SHADER, vertex=XY_TRACE_VERTEX, common="")
        self.axes = _Program(gl, use_es, XY_AXES_SHADER)
        self.composite = _Program(gl, use_es, COMPOSITE_SHADER)
        self.samples = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)
        self.samples.upload(self.COLUMNS, 2, _floats([], self.COLUMNS * 2))
        self.layer = _Target(gl)
        self.count = 0

    def prepare(self, win, width, height):

        count = min(len(win.left), len(win.right))
        points = win.xy_points if 1 < win.xy_points < count else count
        points = min(points, self.COLUMNS)
        if points and points < count:
            # Evenly spaced, ending on the last sample (as the Cairo
            # version picks them).
            step = (count - 1) / max(1, points - 1)
            indices = [round(i * step) for i in range(points)]
            left = [win.left[i] for i in indices]
            right = [win.right[i] for i in indices]
        else:
            left, right = win.left[:count], win.right[:count]
        self.count = len(left)
        if self.count >= 2:
            self.samples.upload_region(0, 0, self.count, 1, _floats(left, self.count))
            self.samples.upload_region(0, 1, self.count, 1, _floats(right, self.count))

        if win.maintain_aspect_ratio:
            side = min(width, height)
            box = ((width - side) / 2, (height - side) / 2, side, side)
        else:
            box = (0, 0, width, height)
        base = min(box[2], box[3]) / 2 - 8
        self.box = box
        self.show_axes = win.show_labels
        self.axis = win.canvas_foreground_rgba(0.15)

        solid = win.color_mode in ("solid", "classic")
        if not solid:
            key = ("xy", win.color_mode, win.reverse_colors, win.color_signature, _main_version())
            if key != self.lut_key:
                self.upload_lut(key, [[win.mode_color(i / 255) for i in range(256)]])

        p = self.program
        self.gl.glUseProgram(p.id)
        self.samples.bind(1)
        p.set_int("u_samples", 1)
        p.set_int("u_count", self.count)
        p.set_int("u_curved", 1 if win.xy_curved else 0)
        p.set_int("u_sub", self.CURVE_STEPS if win.xy_curved and self.count > 2 else 1)
        p.set_int("u_gonio", 1 if win.xy_goniometer else 0)
        p.set("u_size", width, height)
        p.set("u_view", box[0] + box[2] / 2, box[1] + box[3] / 2,
              base * win.scope_scale_x, base * win.scope_scale_y)
        p.set("u_half_width", win.xy_line_width / 2)
        p.set_int("u_color_mode", 0 if solid else 1)
        p.set("u_color", win.color.red, win.color.green, win.color.blue)
        self.sub = self.CURVE_STEPS if win.xy_curved and self.count > 2 else 1

    def _full_window(self, program, width, height, scale):

        program.set("u_size", width, height)
        program.set("u_scale", scale)
        program.set("u_content_h", height)
        program.set_int("u_reflect", 0)
        program.set_int("u_lut", 0)
        self.gl.glDrawArrays(GL_TRIANGLES, 0, 3)

    def draw(self, canvas, width, height, scale):

        gl = self.gl
        gl.glEnable(GL_BLEND)
        gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)

        if self.show_axes:
            gl.glUseProgram(self.axes.id)
            self.axes.set("u_box", *self.box)
            self.axes.set("u_axis", *self.axis)
            self._full_window(self.axes, width, height, scale)

        if self.count >= 2:
            viewport = (ctypes.c_int * 4)()
            gl.glGetIntegerv(GL_VIEWPORT, viewport)
            previous = self.layer.begin(viewport[2], viewport[3])
            gl.glBlendEquation(GL_MAX)
            gl.glBlendFuncSeparate(GL_ONE, GL_ONE, GL_ONE, GL_ONE)
            p = self.program
            gl.glUseProgram(p.id)
            p.set("u_scale", scale)
            gl.glDrawArrays(GL_TRIANGLES, 0, (self.count - 1) * self.sub * 6)
            self.layer.end(previous)
            gl.glBlendEquation(GL_FUNC_ADD)
            gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)

            gl.glUseProgram(self.composite.id)
            self.layer.texture.bind(2)
            self.composite.set_int("u_layer", 2)
            self.composite.set("u_opacity", 0.85)
            self._full_window(self.composite, width, height, scale)

        gl.glDisable(GL_BLEND)

    def delete(self):

        super().delete()
        self.axes.delete()
        self.composite.delete()
        self.samples.delete()
        self.layer.delete()


# Vector Scope: a phosphor trail kept in an offscreen buffer. Each
# frame it fades toward the background (Persistence), the new dots go
# on through a MAX-blended layer at 85% (Cairo filled them as one path,
# so overlapping dots didn't add up), and the trail is laid on the
# window with the axes and full-scale diamond over it.
VECTOR_FADE_SHADER = """
uniform vec4 u_fade;        // premultiplied colour to lay over

vec4 content(vec2 p) {
    return u_fade;
}
"""

VECTOR_DOTS_VERTEX = """
uniform sampler2D u_samples;  // R32F, n x 2 (row 0 L, row 1 R)
uniform int u_count;
uniform vec2 u_size;
uniform vec4 u_view;          // cx, cy, scale x, scale y
uniform float u_half_dot;
uniform float u_scale;
flat out vec2 v_centre;
flat out float v_level;
out vec2 v_p;

void main() {
    int i = gl_VertexID / 6;
    int corner = gl_VertexID - i * 6;
    float l = texelFetch(u_samples, ivec2(i, 0), 0).r;
    float r = texelFetch(u_samples, ivec2(i, 1), 0).r;
    float mid = (l + r) * 0.70710678;
    float side = (l - r) * 0.70710678;
    v_centre = vec2(u_view.x + side * u_view.z, u_view.y - mid * u_view.w);
    v_level = float(i * 64 / max(1, u_count - 1)) / 64.0;
    vec2 corners[6] = vec2[6](vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(1.0, 1.0),
                              vec2(-1.0, -1.0), vec2(1.0, 1.0), vec2(-1.0, 1.0));
    vec2 p = v_centre + corners[corner] * (u_half_dot + 1.0 / u_scale);
    v_p = p;
    gl_Position = vec4(p.x / u_size.x * 2.0 - 1.0, 1.0 - p.y / u_size.y * 2.0, 0.0, 1.0);
}
"""

VECTOR_DOTS_SHADER = """
uniform sampler2D u_lut;
uniform int u_color_mode;
uniform vec3 u_color;
uniform float u_half_dot;
uniform float u_scale;
flat in vec2 v_centre;
flat in float v_level;
in vec2 v_p;
out vec4 frag;

float span(float p, float a, float b) {
    float half_px = 0.5 / u_scale;
    return clamp((min(p + half_px, b) - max(p - half_px, a)) * u_scale, 0.0, 1.0);
}

void main() {
    vec2 lo = v_centre - vec2(u_half_dot);
    vec2 hi = v_centre + vec2(u_half_dot);
    float coverage = span(v_p.x, lo.x, hi.x) * span(v_p.y, lo.y, hi.y);
    if (coverage <= 0.0) discard;
    vec3 c = u_color;
    if (u_color_mode != 0) {
        int i = int(clamp(v_level, 0.0, 1.0) * 255.0 + 0.5);
        c = texelFetch(u_lut, ivec2(i, 0), 0).rgb;
    }
    frag = vec4(c * coverage, coverage);
}
"""

VECTOR_OVERLAY_SHADER = """
uniform sampler2D u_layer;    // the trail
uniform vec4 u_box;           // x, y, w, h of the (letterboxed) square
uniform vec4 u_axis;          // straight alpha
uniform vec4 u_edge;          // diamond: half width, half height, alpha, on

float segment(vec2 p, vec2 a, vec2 b) {
    vec2 ab = b - a;
    float h = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-6), 0.0, 1.0);
    return length(p - a - ab * h);
}

vec4 content(vec2 p) {
    vec4 trail = texelFetch(u_layer, ivec2(gl_FragCoord.xy), 0);
    vec2 c = u_box.xy + u_box.zw * 0.5;
    float v = box(p, vec2(c.x - 0.5, u_box.y), vec2(c.x + 0.5, u_box.y + u_box.w));
    float h = box(p, vec2(u_box.x, c.y - 0.5), vec2(u_box.x + u_box.z, c.y + 0.5));
    float axes = max(v, h) * u_axis.a;
    vec4 col = over(vec4(u_axis.rgb * axes, axes), trail);
    if (u_edge.w > 0.5) {
        vec2 t = c - vec2(0.0, u_edge.y), r = c + vec2(u_edge.x, 0.0);
        vec2 b = c + vec2(0.0, u_edge.y), l = c - vec2(u_edge.x, 0.0);
        float d = min(min(segment(p, t, r), segment(p, r, b)), min(segment(p, b, l), segment(p, l, t)));
        float a = clamp((0.5 - d) * u_scale + 0.5, 0.0, 1.0) * u_edge.z;
        col = over(vec4(u_axis.rgb * a, a), col);
    }
    return col;
}
"""


class VectorScopeRenderer(_Renderer):

    COLUMNS = 4096
    CORR_INTERVAL = 0.1     # how often the Corr readout is redrawn

    def __init__(self, gl, use_es):

        super().__init__(gl, use_es, VECTOR_DOTS_SHADER, vertex=VECTOR_DOTS_VERTEX, common="")
        self.fade = _Program(gl, use_es, VECTOR_FADE_SHADER)
        self.composite = _Program(gl, use_es, COMPOSITE_SHADER)
        self.overlay = _Program(gl, use_es, VECTOR_OVERLAY_SHADER)
        self.samples = _Texture(gl, GL_R32F, GL_RED, GL_FLOAT)
        self.samples.upload(self.COLUMNS, 2, _floats([], self.COLUMNS * 2))
        self.trail = _Target(gl)
        self.dots = _Target(gl)
        self.count = 0
        self.trail_key = None
        self.corr_time = 0.0

    def prepare(self, win, width, height):

        import time
        count = min(len(win.left), len(win.right), self.COLUMNS)
        left, right = win.left[:count], win.right[:count]
        self.count = count
        if count:
            self.samples.upload_region(0, 0, count, 1, _floats(left, count))
            self.samples.upload_region(0, 1, count, 1, _floats(right, count))

        if win.maintain_aspect_ratio:
            side = min(width, height)
            box = ((width - side) / 2, (height - side) / 2, side, side)
        else:
            box = (0, 0, width, height)
        radius = min(box[2], box[3]) / 2 - 12
        base = radius / math.sqrt(2)
        scale_x = base * win.scope_scale_x
        scale_y = base * win.scope_scale_y
        if win.vector_auto_gain and count:
            scale_x, scale_y = (v * win.vector_auto_gain_step(left, right) for v in (scale_x, scale_y))
        self.box = box
        self.edge = (base * win.scope_scale_x, base * win.scope_scale_y, 0.12,
                     0.0 if win.vector_auto_gain else 1.0)
        self.axis = win.canvas_foreground_rgba(0.18)
        self.opaque = win.background_is_opaque()
        self.bg = win.canvas_background_rgb()
        self.persistence = win.vector_persistence

        if win.show_labels:
            now = time.monotonic()
            if now - self.corr_time >= self.CORR_INTERVAL:
                self.corr_time = now
                win.queue_axes_redraw()     # the Corr readout lives there

        solid = win.color_mode in ("solid", "classic")
        if not solid:
            key = ("vector", win.color_mode, win.reverse_colors, win.color_signature, _main_version())
            if key != self.lut_key:
                self.upload_lut(key, [[win.mode_color(i / 255) for i in range(256)]])

        p = self.program
        self.gl.glUseProgram(p.id)
        self.samples.bind(1)
        p.set_int("u_samples", 1)
        p.set_int("u_count", count)
        p.set("u_size", width, height)
        p.set("u_view", box[0] + box[2] / 2, box[1] + box[3] / 2, scale_x, scale_y)
        p.set("u_half_dot", win.vector_dot_size / 2)
        p.set_int("u_color_mode", 0 if solid else 1)
        p.set("u_color", win.color.red, win.color.green, win.color.blue)

    def _full_window(self, program, width, height, scale):

        program.set("u_size", width, height)
        program.set("u_scale", scale)
        program.set("u_content_h", height)
        program.set_int("u_reflect", 0)
        program.set_int("u_lut", 0)
        self.gl.glDrawArrays(GL_TRIANGLES, 0, 3)

    def draw(self, canvas, width, height, scale):

        gl = self.gl
        viewport = (ctypes.c_int * 4)()
        gl.glGetIntegerv(GL_VIEWPORT, viewport)
        fb = (viewport[2], viewport[3])
        gl.glEnable(GL_BLEND)

        # Fade the trail (or start it: background colour when opaque).
        key = (fb, self.opaque, tuple(self.bg))
        previous = self.trail.begin(*fb, clear=False)
        if self.trail.fresh or key != self.trail_key:
            if self.opaque:
                gl.glClearColor(self.bg[0], self.bg[1], self.bg[2], 1.0)
            else:
                gl.glClearColor(0.0, 0.0, 0.0, 0.0)
            gl.glClear(GL_COLOR_BUFFER_BIT)
            self.trail_key = key
        fade = 1.0 - self.persistence
        gl.glUseProgram(self.fade.id)
        if self.opaque:
            gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
            self.fade.set("u_fade", self.bg[0] * fade, self.bg[1] * fade, self.bg[2] * fade, fade)
        else:
            # Cairo's DEST_OUT: everything already there times persistence.
            gl.glBlendFuncSeparate(GL_ZERO, GL_ONE_MINUS_SRC_ALPHA, GL_ZERO, GL_ONE_MINUS_SRC_ALPHA)
            self.fade.set("u_fade", 0.0, 0.0, 0.0, fade)
        self._full_window(self.fade, width, height, scale)
        self.trail.end(previous)

        if self.count:
            # This frame's dots, overlaps not adding up...
            previous = self.dots.begin(*fb)
            gl.glBlendEquation(GL_MAX)
            gl.glBlendFuncSeparate(GL_ONE, GL_ONE, GL_ONE, GL_ONE)
            p = self.program
            gl.glUseProgram(p.id)
            p.set("u_scale", scale)
            gl.glDrawArrays(GL_TRIANGLES, 0, self.count * 6)
            gl.glBlendEquation(GL_FUNC_ADD)
            self.dots.end(previous)

            # ...then onto the trail at 85%.
            previous = self.trail.begin(*fb, clear=False)
            gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
            gl.glUseProgram(self.composite.id)
            self.dots.texture.bind(2)
            self.composite.set_int("u_layer", 2)
            self.composite.set("u_opacity", 0.85)
            self._full_window(self.composite, width, height, scale)
            self.trail.end(previous)

        gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
        gl.glUseProgram(self.overlay.id)
        self.trail.texture.bind(2)
        self.overlay.set_int("u_layer", 2)
        self.overlay.set("u_box", *self.box)
        self.overlay.set("u_axis", *self.axis)
        self.overlay.set("u_edge", *self.edge)
        self._full_window(self.overlay, width, height, scale)
        gl.glDisable(GL_BLEND)

    def delete(self):

        super().delete()
        for thing in (self.fade, self.composite, self.overlay, self.samples, self.trail, self.dots):
            thing.delete()


RENDERERS = {
    "spectrum": SpectrumRenderer,
    "spectrogram": SpectrogramRenderer,
    "waterfall": WaterfallRenderer,
    "oscilloscope": OscilloscopeRenderer,
    "xy": XYRenderer,
    "vectorscope": VectorScopeRenderer,
}


def _rgb(color):

    return (color.red, color.green, color.blue)


def _main_version():

    from melange.mini_visualizer_base import MAIN_PALETTE_VERSION
    return MAIN_PALETTE_VERSION[0]


# --- the canvas -----------------------------------------------------------

class MiniGLCanvas(Gtk.GLArea):
    """Draws one mini visualizer window's kind with GL. on_failed is
    called (once) if GL can't be used, so the window can go back to
    drawing with Cairo."""

    def __init__(self, window, on_failed):

        super().__init__()
        self.window = window
        self.on_failed = on_failed
        self.renderer = None
        self.vao = None
        self.failed = False

        self.set_required_version(3, 3)
        if getattr(RENDERERS.get(window.kind), "DEPTH", False):
            self.set_has_depth_buffer(True)
        # Transparent background mode needs an alpha channel (GTK 4.20
        # dropped set_has_alpha; older ones default to opaque).
        if hasattr(self, "set_has_alpha"):
            self.set_has_alpha(True)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_target(False)

        self.connect("realize", self.on_realize)
        self.connect("unrealize", self.on_unrealize)
        self.connect("render", self.on_render)

    def fail(self, message):

        print("mini visualizer GL:", message)
        if not self.failed:
            self.failed = True
            GLib.idle_add(self.on_failed)

    def on_realize(self, area):

        self.make_current()
        if self.get_error() is not None:
            self.fail(self.get_error().message)
            return

        gl = _load_gl()
        if gl is None:
            self.fail(f"libGL couldn't be loaded ({_gl_error})")
            return

        try:
            self.renderer = RENDERERS[self.window.kind](gl, self.get_context().get_use_es())
        except (RuntimeError, KeyError) as error:
            self.fail(str(error))
            return

        vao = ctypes.c_uint()
        gl.glGenVertexArrays(1, ctypes.byref(vao))
        self.vao = vao.value

    def on_unrealize(self, area):

        self.make_current()
        if self.get_error() is not None:
            return
        if self.renderer is not None:
            self.renderer.delete()
            self.renderer = None
        if self.vao is not None:
            vao = ctypes.c_uint(self.vao)
            _gl.glDeleteVertexArrays(1, ctypes.byref(vao))
            self.vao = None

    def on_render(self, area, context):

        if self.renderer is None:
            return False

        gl = _gl
        win = self.window
        win.frames_drawn += 1
        width = max(1, self.get_width())
        height = max(1, self.get_height())

        viewport = (ctypes.c_int * 4)()
        gl.glGetIntegerv(GL_VIEWPORT, viewport)
        fb_width, fb_height = viewport[2], viewport[3]
        scale = fb_width / width if fb_width else 1.0

        rgb = win.background_rgb()
        if rgb is None:
            gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        else:
            gl.glClearColor(rgb[0], rgb[1], rgb[2], 1.0)
        gl.glClear(GL_COLOR_BUFFER_BIT | (GL_DEPTH_BUFFER_BIT if self.renderer.DEPTH else 0))

        with win.effective_colors():
            self.renderer.prepare(win, width, height)

        if hasattr(self.renderer, "draw"):
            # Its own geometry, no Mirror Reflection.
            self.renderer.lut.bind(0)
            self.renderer.program.set_int("u_lut", 0)
            gl.glBindVertexArray(self.vao)
            self.renderer.draw(self, width, height, scale)
            gl.glBindVertexArray(0)
            return True

        mirror = win.mirror_reflection
        content_h = height * 0.7 if mirror else height

        program = self.renderer.program
        self.renderer.lut.bind(0)
        program.set_int("u_lut", 0)
        program.set("u_size", width, height)
        program.set("u_scale", scale)
        program.set("u_content_h", content_h)

        gl.glEnable(GL_BLEND)
        gl.glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
        gl.glBindVertexArray(self.vao)

        split = int(round(fb_height - content_h * scale))   # GL y of the seam
        gl.glEnable(GL_SCISSOR_TEST)
        gl.glScissor(0, split, fb_width, fb_height - split)
        program.set_int("u_reflect", 0)
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)

        if mirror:
            gl.glScissor(0, 0, fb_width, split)
            program.set_int("u_reflect", 1)
            gl.glDrawArrays(GL_TRIANGLES, 0, 3)

        gl.glDisable(GL_SCISSOR_TEST)
        gl.glDisable(GL_BLEND)
        gl.glBindVertexArray(0)

        return True
