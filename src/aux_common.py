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
import random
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

# Sentinel icon_name (not a real GTK icon-theme name) meaning "draw
# the DVD logo" (see draw_dvd_text_logo) instead of looking anything
# up in the icon theme.
DVD_TEXT_ICON = "__dvd_text__"

# The actual DVD logo - Wikimedia Commons' File:DVD_logo.svg, tagged
# there as public domain (PD-textlogo: simple geometric shapes/text,
# below the threshold of originality for copyright), bundled into
# melange.gresource via melange.gresource.xml. Commons separately
# notes the logo may still be trademark-protected in some
# jurisdictions regardless of its copyright status - noted here, not
# a reason to avoid a nostalgic screensaver parody use like this one.
# Its own viewBox is 1058.4 x 465.84 - draw_dvd_text_logo renders it
# at this aspect ratio rather than stretching it into the square
# bounding box dvd_tick's wall-collision math uses.
DVD_LOGO_RESOURCE = "/com/cameronlp/Melange/dvd-logo.svg"
DVD_LOGO_ASPECT = 1058.4 / 465.84

# Same idea as DVD_TEXT_ICON - the real Tux, Larry Ewing's original
# artwork (freely licensed: usage is permitted provided Larry Ewing
# and The GIMP are credited - see README's Credits section), fetched
# from the URL the user gave and bundled the same way as the DVD logo
# (src/tux.svg, melange.gresource.xml). Its own viewBox is 216 x 256
# (taller than wide, unlike the DVD logo's wide wordmark) and it's
# genuinely full-color (confirmed via its own fill attributes: black,
# off-white, several yellow/orange shades for the beak and feet) - so
# draw_tux_icon shows it as-is rather than recoloring it, the same
# choice already made for the full-color app-logo option. Falls back
# to an original, simple Cairo-drawn penguin doodle (not a
# reproduction of Ewing's specific linework) if the bundled resource
# ever fails to load.
TUX_ICON = "__tux__"
TUX_RESOURCE = "/com/cameronlp/Melange/tux.svg"
TUX_ASPECT = 216 / 256

# icon name -> menu label, offered in the DVD Bounce window's settings
# popover. The wordmark is first/default - it's the whole reason this
# window is called "DVD Bounce"; the rest (Tux, the app's own icon,
# then a few GTK stock icons guaranteed present in any icon theme) are
# just alternatives.
DVD_ICON_CHOICES = [
    (DVD_TEXT_ICON, "DVD Logo"),
    (TUX_ICON, "Tux"),
    ("com.cameronlp.Melange", "Melange Logo"),
    ("starred-symbolic", "Star"),
    ("emote-love-symbolic", "Heart"),
    ("weather-clear-symbolic", "Sun"),
    ("face-smile-symbolic", "Smiley"),
    ("network-wireless-symbolic", "Wireless"),
]

DVD_BASE_SIZE = 72

# Cycled through on every wall bounce - the actual iconic part of a
# "DVD screensaver", not just a bouncing shape. Size/speed react
# continuously to audio level instead (see dvd_tick) since a
# continuous color shift would fight with the discrete per-bounce one.
DVD_BOUNCE_COLOR_HEXES = [
    "#e6394b", "#33cc55", "#3399ff", "#ffcc33",
    "#cc66ff", "#ff9933", "#33cccc", "#ff66aa",
]

# ~60fps - the DVD icon needs to keep moving even between audio
# chunks (silence, or a slow chunk rate), unlike every other aux
# window kind here, which only ever redraws in response to push_audio
# arriving. A dedicated per-window GLib timer decouples its animation
# from the audio delivery rate entirely.
DVD_TICK_INTERVAL_MS = 16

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
SPECTRAL_AUX_KINDS = ("spectrum", "spectrogram", "waterfall")

# Spectral kinds that read only the mono mix, never the per-channel
# samples (self.left / self.right): with only these open, the forwarder
# skips building the left/right lists.
MONO_ONLY_AUX_KINDS = ("spectrum", "spectrogram", "waterfall")

# Precomputed once - a plain Hann window, tapering the analysis
# buffer's edges to reduce spectral leakage (energy smearing into
# neighboring bins that a hard-edged buffer would otherwise cause).
_HANN_WINDOW = [
    0.5 - 0.5 * math.cos(2 * math.pi * i / (FFT_SIZE - 1))
    for i in range(FFT_SIZE)
]


def random_bounce_color():

    color = Gdk.RGBA()
    color.parse(random.choice(DVD_BOUNCE_COLOR_HEXES))

    return color


# RMS of one channel's chunk (VU meter, DVD Bounce). math.sumprod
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


class BassOnsetDetector:
    """Beats as onsets in the bass: the rise in log-compressed FFT
    magnitude over 30-120 Hz from one audio chunk to the next (spectral
    flux), counted when it's `k` standard deviations above its average
    over the last ~1.5 s, at most every COOLDOWN seconds. Fed once per
    chunk (push_audio), not per frame.

    Measured on real music (2026-12-20, one-minute excerpts, scored by
    how tightly the hits line up with each track's tempo, 0..1): it
    follows a steady loud kick, where "louder than the last second's
    average" (DVD Bounce's energy threshold) sees almost nothing - 2
    beats a minute on a hardcore track (0.00) vs 142 (0.78) - and is
    tighter on indie rock (0.67 -> 0.83) and other hardcore (0.79 ->
    0.89). Soft, bass-guitar-heavy pop stays loose (0.42 -> 0.46)."""

    LOW_HZ, HIGH_HZ = 30, 120
    COOLDOWN = 0.25
    HISTORY = 64  # chunks, ~1.5 s
    # Flux below this is never a beat: a steady tone's window leakage
    # wobbles up to ~0.7 between chunks (8 false beats in 3 s at 0.5),
    # a kick rises by several. 1.5 left the real-music results as they
    # were.
    FLOOR = 1.5

    def __init__(self):

        self.buffer = deque([0.0] * FFT_SIZE, maxlen=FFT_SIZE)
        self.low = max(1, int(self.LOW_HZ * FFT_SIZE / SAMPLE_RATE))
        self.high = int(self.HIGH_HZ * FFT_SIZE / SAMPLE_RATE) + 1
        self.previous = None
        self.history = deque(maxlen=self.HISTORY)
        self.last_flux = 0.0
        self.last_beat = -math.inf
        self.clock = 0.0

    @staticmethod
    def threshold_sd(sensitivity):
        """Beat Sensitivity (1.05-2.5, higher catches more beats) -> how
        many standard deviations above average a rise must be: 1.05 ->
        2.5, 1.4 (default) -> 1.5, 2.5 -> 0.75. It used to go the other
        way (higher = stricter), so turning it up to get more reaction
        got fewer beats: on live music at 2.5, 65 a minute against 146
        now (2026-12-20)."""

        if sensitivity <= 1.4:
            return 1.5 + (1.4 - sensitivity) / 0.35
        return 1.5 - (sensitivity - 1.4) / 1.1 * 0.75

    def push(self, left, right, sensitivity=1.4):
        """Feed one chunk; whether a beat starts in it. `sensitivity`
        is the Beat Sensitivity setting: see threshold_sd."""

        count = min(len(left), len(right))
        if not count:
            return False
        self.buffer.extend([(l + r) * 0.5 for l, r in zip(left, right)])
        self.clock += count / SAMPLE_RATE

        bins = spectrum_magnitudes(list(self.buffer))[self.low:self.high]
        levels = [math.log1p(m * 10.0) for m in bins]
        previous, self.previous = self.previous, levels
        if previous is None:
            return False
        flux = sum(max(0.0, a - b) for a, b in zip(levels, previous))

        history = self.history
        if len(history) > 2:
            mean = sum(history) / len(history)
            spread = math.sqrt(sum((f - mean) ** 2 for f in history) / len(history))
        else:
            mean = spread = math.inf
        history.append(flux)

        rising, self.last_flux = flux >= self.last_flux, flux
        k = self.threshold_sd(sensitivity)
        if (
            rising
            and flux > self.FLOOR
            and flux > mean + k * spread
            and self.clock - self.last_beat >= self.COOLDOWN
        ):
            self.last_beat = self.clock
            return True
        return False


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
