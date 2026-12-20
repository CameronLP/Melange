# aux_common.py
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


"""Constants and audio helpers shared by the mini visualizer window
(aux_window.py) and its per-kind modules (melange/kinds/)."""

import colorsys
import json
from pathlib import Path
import math
import operator
import cmath
import ctypes
from array import array
import time
from collections import deque

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")

from melange.cursor_hider import FullscreenCursorHider
from melange.mini_gl import MiniGLCanvas, wants_gl
from gi.repository import Gtk, Adw, Gdk, Gio, GLib, GdkPixbuf, GObject
import cairo

# Shared window behaviour, colours and settings persistence (step 1 of
# splitting this module up); window.py's imports of the last two still
# come through here.
from melange.mini_visualizer_base import (
    AUX_MIN_HEIGHT,
    AUX_MIN_WIDTH,
    AUX_WINDOW_TITLES,
    BACKGROUND_CHOICES,
    MAIN_DOMINANT,
    MAIN_PALETTE_VERSION,
    METER_STYLE_CHOICES,
    MiniVisualizerWindow,
    make_fps_label,
    keep_below_header,
    PALETTE_CHOICES,
    PALETTE_STOPS,
    PEAK_HOLD_COLOR_CHOICES,
    PEAK_HOLD_TINT_CHOICES,
    SAVED_SETTINGS,
    STYLE_CHOICES,
    VIEW_DEFAULTS,
    VIEW_HINT,
    VIEW_KINDS,
    _PALETTE_LUTS,
    decode_setting,
    encode_setting,
    gradient_color,
    palette_color,
    saved_kind_settings,
    reset_all_saved_settings,
    scale_level_for_color,
    update_main_visualizer_palette,
)


# Oscilloscope: how many past samples are kept in its rolling buffer
# (push_audio appends into it) versus how many of those are actually
# shown at once (the "time base" - user-adjustable, see below). The
# buffer needs to hold more than the display window so a trigger point
# can be searched for with enough trailing samples left to fill a full
# display window past it (see find_trigger_index).

SCOPE_BUFFER_SAMPLES = 4096
SCOPE_DEFAULT_TIME_BASE = 1024

# vu_style key -> settings-popover dropdown label. "bars" first/
# default - the original look.
VU_STYLE_CHOICES = [
    ("bars", "Bars"),
    ("led", "LED Segments"),
    ("needle", "Needle"),
]

SPECTRUM_STYLE_CHOICES = [
    ("bars", "Bars"),
    ("smooth", "Smooth"),
    ("led", "LED Segments"),
]

SPECTRUM_GRADIENT_CHOICES = [
    ("vertical", "Vertical"),
    ("lengthwise", "Lengthwise"),
]

LED_PEAK_STYLE_CHOICES = [
    ("line", "Line"),
    ("outline", "Outline"),
    ("filled", "Filled"),
]

# How many past frames the spectrogram keeps on screen at once, and
# how far apart (in wall-clock time) those frames are taken - a new
# column every FFT_SIZE samples (~11.6ms at 44100Hz) would scroll by
# far too fast to read, so this decouples the waterfall's scroll speed
# from the FFT's own analysis rate.
SPECTROGRAM_COLUMNS = 200
SPECTROGRAM_FRAME_INTERVAL = 0.05

# 3D Waterfall - rows of per-bin FFT magnitude over time on a
# rotatable oblique camera, each cell coloured by its level and
# (waterfall_height_scale) lifted by it. A couple dozen rows read fine
# rotated, and the cadence is a little slower than the Spectrogram's.
# It also stands in for the old 3D Terrain kind (see
# saved_kind_settings).
WATERFALL_ROWS = 36
WATERFALL_FRAME_INTERVAL = 0.08


# "Main Visualizer" palette: colors sampled from the main window's
# current frame (update_main_visualizer_palette, fed from
# projectm_view.sample_colors twice a second while a mini visualizer is
# open). Neutral until the first sample arrives.
PALETTE_STOPS["main"] = [(0.08, 0.08, 0.12), (0.25, 0.25, 0.35), (0.5, 0.5, 0.65), (0.75, 0.75, 0.88), (1.0, 1.0, 1.0)]


# The pipeline in window.py (start_system_audio) is hardcoded to this
# rate, so the spectrum window's bin-to-frequency mapping can be too.
SAMPLE_RATE = 44100

# Empirical VU-meter calibration - see draw_vu_meter.
VU_GAIN = 1.8

# Must be a power of two (this FFT is plain radix-2 Cooley-Tukey).
# Frequency resolution is SAMPLE_RATE/FFT_SIZE per bin (~21.5Hz at
# 2048) - this is the classic STFT time/frequency trade-off: a bigger
# window resolves lower frequencies more distinctly (see
# bars_from_magnitudes - at 512 samples/~86Hz-per-bin, many of the
# low, log-spaced bars/rows below a few hundred Hz span *less than one
# bin's width* and end up reading the exact same bin, showing as
# several bars/rows moving in lockstep) at the cost of needing more
# buffered audio (2048 samples is ~46ms of latency/staleness - still
# imperceptible for a passive visualizer, unlike the main audio path).
FFT_SIZE = 2048

# Rainbow/per-point-colored traces quantize the per-point palette level
# down to this many steps and stroke each same-color *run* as one path,
# instead of one stroke() per point - 2048 per frame on Oscilloscope
# with Time Base maxed, which profiled at 15-20ms/frame (see
# docs/mini-viz-cpu-efficiency.md), nearly all of it per-segment
# stroke() overhead. 64 steps across the level range is finer than the
# banding a moving trace can show; the palette LUTs are 256-1024
# steps, so runs still read as a smooth gradient. Oscilloscope's
# "vertical" gradient direction (color by amplitude, not position)
# can change bucket between adjacent points, degrading runs back to
# single segments - the same cost as before the change, never worse.
RAINBOW_RUN_STEPS = 64


def rainbow_run_key(level):
    """0..1 level -> quantized run bucket (0..RAINBOW_RUN_STEPS)."""

    return min(RAINBOW_RUN_STEPS, int(max(0.0, min(1.0, level)) * RAINBOW_RUN_STEPS))


def rainbow_run_level(key):
    """Run bucket -> the representative level its color is drawn at."""

    return min(1.0, key / RAINBOW_RUN_STEPS)


# The kinds whose drawing reads the spectrum FFT (see push_audio and
# window.py's forward_audio_to_aux_windows - the shared mono mix/FFT is
# only maintained while at least one of these is open with neutral
# gain).
SPECTRAL_AUX_KINDS = (
    "spectrum", "spectrogram", "waterfall",
    "radial", "chroma", "rings", "tunnel", "speaker", "fountain", "tuner",
    "starfield", "terrain", "bloom", "pianoroll", "retro",
)

# Spectral kinds that read only the mono mix, never the per-channel
# samples (self.left / self.right): with only these open, the forwarder
# skips building the left/right lists.
MONO_ONLY_AUX_KINDS = SPECTRAL_AUX_KINDS

# The kinds added after the Fun group went (kinds/animated.py has the
# hooks they share); each draws with draw_<kind>.
NEW_AUX_KINDS = (
    "radial", "chroma", "loudness", "speaker", "stereo", "rings",
    "trails", "tunnel", "dynamics", "tuner", "fountain",
    "starfield", "terrain", "polar", "bloom", "pianoroll", "retro",
)

# Kinds that move between audio chunks (a spring, flying rings,
# particles): drawn on their own timer at the Frame Rate rather than
# per chunk, which on some outputs is only ~23 a second. See
# kinds/animated.py.
ANIMATED_AUX_KINDS = (
    "speaker", "tunnel", "fountain", "starfield", "terrain", "bloom", "retro",
)

# Precomputed once - a plain Hann window, tapering the analysis
# buffer's edges to reduce spectral leakage (energy smearing into
# neighboring bins that a hard-edged buffer would otherwise cause).
_HANN_WINDOW = [
    0.5 - 0.5 * math.cos(2 * math.pi * i / (FFT_SIZE - 1))
    for i in range(FFT_SIZE)
]


# RMS of one channel's chunk (VU meter). math.sumprod
# loops in C, ~5x faster than summing squares in a generator.
def rms(samples):

    if not samples:
        return 0.0

    return math.sqrt(math.sumprod(samples, samples) / len(samples))


# Bit-reversal permutation and twiddle factors per FFT length, built
# once - the old recursive FFT recomputed cmath.exp() for every
# butterfly (~14 million calls per 30s with the aux windows open, its
# single biggest cost in a profile).
_FFT_TABLES = {}


def _fft_tables(n):

    tables = _FFT_TABLES.get(n)

    if tables is None:
        bits = n.bit_length() - 1
        bitrev = [int(format(i, f"0{bits}b")[::-1], 2) for i in range(n)]
        twiddles = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
        tables = _FFT_TABLES[n] = (bitrev, twiddles)

    return tables


def _complex_fft_in_place(a):

    # Iterative radix-2 Cooley-Tukey; `a` must already be in
    # bit-reversed order. Power-of-two lengths only.
    n = len(a)
    _, twiddles = _fft_tables(n)
    size = 2

    while size <= n:

        half = size // 2
        step = n // size

        for k in range(half):

            w = twiddles[k * step]

            for top in range(k, n, size):
                bottom = top + half
                t = w * a[bottom]
                u = a[top]
                a[top] = u + t
                a[bottom] = u - t

        size *= 2


def real_fft_magnitudes(samples):

    # Magnitudes of bins 0..n/2-1 of a real signal's FFT, computed with
    # one n/2-point complex FFT (even samples as the real part, odd as
    # the imaginary part) plus a split step - half the butterflies of
    # a full n-point transform, since the input has no imaginary part
    # anyway. Matches the old full recursive FFT's magnitudes to
    # ~1e-14, ~4x faster.
    n = len(samples)
    m = n // 2
    bitrev, _ = _fft_tables(m)
    _, twiddles_n = _fft_tables(n)

    z = [complex(samples[2 * i], samples[2 * i + 1]) for i in bitrev]
    _complex_fft_in_place(z)

    magnitudes = [0.0] * m

    for k in range(m):
        zk = z[k]
        zc = z[-k % m].conjugate()
        even = (zk + zc) * 0.5
        odd = (zk - zc) * -0.5j
        magnitudes[k] = abs(even + twiddles_n[k] * odd)

    return magnitudes


# GStreamer's own C FFT (libgstfft, in every GNOME runtime), through
# ctypes: (gst_fft_f32_fft, handle, input floats, output floats), or
# False if it can't be loaded - the pure-Python FFT above is then used.
# Same transform, window and scale as real_fft_magnitudes (unnormalized
# forward FFT; matches it to ~2e-5 relative in float32), ~4x faster
# per call; the remaining cost is the Python-side windowing and
# magnitudes. The shared FFT runs once per audio chunk (~24/s) while a
# spectral mini visualizer is open.
_GST_FFT = None


def _gst_fft():

    global _GST_FFT

    if _GST_FFT is None:
        try:
            lib = ctypes.CDLL("libgstfft-1.0.so.0")
            lib.gst_fft_f32_new.restype = ctypes.c_void_p
            lib.gst_fft_f32_new.argtypes = [ctypes.c_int, ctypes.c_bool]
            lib.gst_fft_f32_fft.restype = None
            lib.gst_fft_f32_fft.argtypes = [ctypes.c_void_p] * 3
            lib.gst_fft_f32_window.restype = None
            lib.gst_fft_f32_window.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]

            handle = lib.gst_fft_f32_new(FFT_SIZE, False)

            if not handle:
                raise OSError("gst_fft_f32_new failed")

            _GST_FFT = (
                lib.gst_fft_f32_fft,
                lib.gst_fft_f32_window,
                handle,
                (ctypes.c_float * FFT_SIZE)(),
                # FFT_SIZE / 2 + 1 complex results, as float pairs.
                (ctypes.c_float * (FFT_SIZE + 2))(),
            )
        except (OSError, AttributeError) as error:
            print("Mini visualizers: libgstfft unavailable, using the Python FFT:", error)
            _GST_FFT = False

    return _GST_FFT


GST_FFT_WINDOW_HANN = 2


def spectrum_magnitudes(buffer):

    if len(buffer) != FFT_SIZE:
        raise ValueError(
            f"spectrum_magnitudes expects exactly {FFT_SIZE} samples, got {len(buffer)}"
        )

    fft = _gst_fft()

    if not fft:
        return real_fft_magnitudes([s * w for s, w in zip(buffer, _HANN_WINDOW)])

    # Copy in one memmove and window in C: the per-sample Python loop
    # and element-wise ctypes assignment were most of this function's
    # cost. GStreamer's Hann is the periodic form (i / N rather than
    # i / (N - 1)): at most 0.0012 off the Python window's values.
    run, window, handle, time_data, freq_data = fft
    samples = array("f", buffer)
    ctypes.memmove(time_data, samples.buffer_info()[0], FFT_SIZE * 4)
    window(handle, time_data, GST_FFT_WINDOW_HANN)
    run(handle, time_data, freq_data)
    pairs = freq_data[:FFT_SIZE]

    return list(map(math.hypot, pairs[0::2], pairs[1::2]))


# Other FFT lengths (the Tuner's 8192), one libgstfft handle each.
_GST_FFT_SIZED = {}


def fft_magnitudes(samples):
    """Hann-windowed magnitudes of bins 0..n/2-1 for any power-of-two
    length n; spectrum_magnitudes is the FFT_SIZE case."""

    n = len(samples)
    if n == FFT_SIZE:
        return spectrum_magnitudes(samples)

    fft = _gst_fft()
    if not fft:
        hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]
        return real_fft_magnitudes([s * w for s, w in zip(samples, hann)])

    sized = _GST_FFT_SIZED.get(n)
    if sized is None:
        lib = ctypes.CDLL("libgstfft-1.0.so.0")
        # A new CDLL object: its functions need their types again (an
        # untyped return would cut the 64-bit handle to an int).
        lib.gst_fft_f32_new.restype = ctypes.c_void_p
        lib.gst_fft_f32_new.argtypes = [ctypes.c_int, ctypes.c_bool]
        handle = lib.gst_fft_f32_new(n, False)
        if not handle:
            return real_fft_magnitudes(
                [s * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i, s in enumerate(samples)]
            )
        sized = _GST_FFT_SIZED[n] = (
            handle, (ctypes.c_float * n)(), (ctypes.c_float * (n + 2))()
        )

    run, window = fft[0], fft[1]
    handle, time_data, freq_data = sized
    data = array("f", samples)
    ctypes.memmove(time_data, data.buffer_info()[0], n * 4)
    window(handle, time_data, GST_FFT_WINDOW_HANN)
    run(handle, time_data, freq_data)
    pairs = freq_data[:n]

    return list(map(math.hypot, pairs[0::2], pairs[1::2]))


def band_level(magnitudes, f_lo, f_hi, fft_size=FFT_SIZE):
    """0..1 level of the loudest bin between f_lo and f_hi, on the same
    scale as the Spectrum's bars (a full-scale sine reads ~1)."""

    bin_hz = SAMPLE_RATE / fft_size
    lo = max(0, int(f_lo / bin_hz))
    hi = min(len(magnitudes), max(lo + 1, int(math.ceil(f_hi / bin_hz))))
    if lo >= hi:
        return 0.0
    peak = max(magnitudes[lo:hi])
    return math.sqrt(min(peak / (fft_size / 4), 1.0))


def log_bands(f_min, f_max, count):
    """`count` log-spaced (f_lo, f_hi) bands covering f_min..f_max."""

    f_max = max(f_max, f_min * 2)
    ratio = f_max / f_min
    return [
        (f_min * ratio ** (i / count), f_min * ratio ** ((i + 1) / count))
        for i in range(count)
    ]


class SharedSpectrum:
    """The FFT of the forwarder's shared mono buffer, computed the first
    time a window asks for it after a new chunk. Chunks arrive ~43 times
    a second and frames are drawn at most ~21 (and not at all while a
    window is hidden), so computing it per chunk did twice the work."""

    __slots__ = ("buffer", "_magnitudes")

    def __init__(self, buffer):

        self.buffer = buffer
        self._magnitudes = None

    def magnitudes(self):

        if self._magnitudes is None:
            self._magnitudes = spectrum_magnitudes(self.buffer)
        return self._magnitudes


# Below this width a mini visualizer's header bar keeps only Settings
# and Close: with the fullscreen button and every window button it needs
# about 250 px (the title is already gone below 280).
NARROW_HEADER_WIDTH = 260


def close_only_layout():
    """The system's window-button layout with only Close left, on the
    side the system puts it ("appmenu:minimize,maximize,close" ->
    ":close", "close,minimize:" -> "close:")."""

    layout = Gtk.Settings.get_default().get_property("gtk-decoration-layout") or ":close"
    left, _, right = layout.partition(":")
    if "close" in left.split(","):
        return "close:"
    return ":close"
