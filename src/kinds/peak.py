# kinds/peak.py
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


"""Peak Meter."""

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

from melange.aux_common import (  # noqa: F401 - shared constants and helpers
    SCOPE_BUFFER_SAMPLES,
    SCOPE_DEFAULT_TIME_BASE,
    DVD_TEXT_ICON,
    DVD_LOGO_RESOURCE,
    DVD_LOGO_ASPECT,
    TUX_ICON,
    TUX_RESOURCE,
    TUX_ASPECT,
    DVD_ICON_CHOICES,
    DVD_BASE_SIZE,
    DVD_BOUNCE_COLOR_HEXES,
    DVD_TICK_INTERVAL_MS,
    VU_STYLE_CHOICES,
    SPECTRUM_STYLE_CHOICES,
    SPECTRUM_GRADIENT_CHOICES,
    LED_PEAK_STYLE_CHOICES,
    SPECTROGRAM_COLUMNS,
    SPECTROGRAM_FRAME_INTERVAL,
    WATERFALL_ROWS,
    WATERFALL_FRAME_INTERVAL,
    SAMPLE_RATE,
    VU_GAIN,
    FFT_SIZE,
    RAINBOW_RUN_STEPS,
    rainbow_run_key,
    rainbow_run_level,
    SPECTRAL_AUX_KINDS,
    MONO_ONLY_AUX_KINDS,
    _HANN_WINDOW,
    random_bounce_color,
    rms,
    _FFT_TABLES,
    _fft_tables,
    _complex_fft_in_place,
    real_fft_magnitudes,
    _GST_FFT,
    _gst_fft,
    GST_FFT_WINDOW_HANN,
    spectrum_magnitudes,
    SharedSpectrum,
    NARROW_HEADER_WIDTH,
    close_only_layout,
)


class PeakMixin:
    """Peak Meter. Mixed into AuxVisualizerWindow."""

    def db_frac(self, level):

        # Peak meter Scale: Linear shows the raw amplitude (0..1).
        if self.peak_scale == "linear":
            return max(0.0, min(1.0, level))

        # Linear 0..1 amplitude -> a 0..1 position on a -60..0 dBFS
        # scale. Peak meters are traditionally read in dB, not linear
        # amplitude - most of a track's real dynamic range lives in
        # the top ~20dB, which a linear scale would crush into a
        # sliver at the very top of the bar.
        level = max(level, 1e-5)
        db = max(-60.0, min(0.0, 20 * math.log10(level)))

        return (db + 60.0) / 60.0

    def draw_peak_bar(self, cr, x, y, w, h, level_frac, hold_frac):

        cr.set_source_rgba(1, 1, 1, 0.15)
        cr.rectangle(x, y, w, h)
        cr.fill()

        # Only draw the hold line when it's above the live level —
        # when they overlap in the same spot the hold indicator is
        # invisible and just leaves a ragged edge.
        level_frac = min(level_frac, 1.0)
        if hold_frac is not None:
            hold_frac = min(hold_frac, 1.0)
            show_hold = hold_frac > level_frac + 0.005
        else:
            show_hold = False

        filled_height = h * level_frac

        # Same green/yellow/red convention as the VU Meter/LED
        # segments, but at dB-scaled thresholds appropriate to a peak
        # reading (red only very close to 0dBFS/clipping) rather than
        # the VU Meter's linear ones - a peak meter's red zone means
        # something different (headroom, not perceived loudness).
        self.set_meter_fill(cr, x, y, h, level_frac, (0.8, 0.95))

        cr.rectangle(x, y + (h - filled_height), w, filled_height)
        cr.fill()

        if show_hold:
            hold_y = y + h * (1.0 - hold_frac)
            hold_color = self.meter_color(hold_frac, (0.8, 0.95))

            cr.set_source_rgba(*self.peak_hold_draw_color(base=hold_color))
            hold_h = max(1.0, 2.0 * self.peak_line_thickness)
            cr.rectangle(x, hold_y - hold_h / 2, w, hold_h)
            cr.fill()

    def draw_peak_scale(self, cr, x, y, h):

        last_y = -1e9

        if self.peak_scale == "linear":
            ticks = [(1.0, "1.0"), (0.75, ".75"), (0.5, ".5"), (0.25, ".25"), (0.0, "0")]
        else:
            ticks = [((db + 60) / 60, str(db)) for db in (0, -6, -12, -24, -40, -60)]

        for frac, label in ticks:
            tick_y = y + h * (1.0 - frac)

            # Short meters: drop ticks that would overlap.
            if abs(tick_y - last_y) < 13:
                continue

            last_y = tick_y
            self.draw_text_label(cr, x, tick_y + 3, label)

    def draw_peak_meter(self, cr, width, height):

        self.paint_background(cr)

        # True instantaneous sample peak - no VU_GAIN, unlike the VU
        # Meter. A peak meter exists specifically to show real
        # headroom against 0dBFS, so artificially inflating it the way
        # VU_GAIN inflates RMS for a more usable *linear* VU range
        # would defeat the point.
        peak_l = max((abs(s) for s in self.left), default=0.0)
        peak_r = max((abs(s) for s in self.right), default=0.0)

        self.peak_left = max(peak_l, self.peak_left * self.decay)
        self.peak_right = max(peak_r, self.peak_right * self.decay)

        now = time.monotonic()

        if self.peak_hold:
            self.peak_hold_left, self.peak_hold_left_time = self.update_peak_hold(
                self.peak_left, self.peak_hold_left, self.peak_hold_left_time, now
            )
            self.peak_hold_right, self.peak_hold_right_time = self.update_peak_hold(
                self.peak_right, self.peak_hold_right, self.peak_hold_right_time, now
            )

        hold_l = self.db_frac(self.peak_hold_left) if self.peak_hold else None
        hold_r = self.db_frac(self.peak_hold_right) if self.peak_hold else None

        if width > height * 1.3:
            self.draw_meter_pair_horizontal(
                cr, width, height,
                lambda c, x, y, w, h, level, hold: self.draw_peak_bar(c, x, y, w, h, level, hold),
                self.db_frac(self.peak_left), self.db_frac(self.peak_right),
                hold_l, hold_r,
            )
            return

        margin = 12 if width >= 140 else 6
        scale_width = 26 if self.show_labels else 0
        label_space = 16 if self.show_labels else 0

        bars_x = margin + scale_width
        cell_width = (width - bars_x - margin - margin) / 2
        cell_height = height - margin * 2 - label_space

        left_x = bars_x
        right_x = bars_x + cell_width + margin

        self.draw_peak_bar(
            cr, left_x, margin, cell_width, cell_height,
            self.db_frac(self.peak_left), hold_l
        )
        self.draw_peak_bar(
            cr, right_x, margin, cell_width, cell_height,
            self.db_frac(self.peak_right), hold_r
        )

        if self.show_labels:

            self.draw_peak_scale(cr, margin, margin, cell_height)

            label_y = margin + cell_height + label_space - 3
            self.draw_text_label(cr, left_x + cell_width / 2 - 3, label_y, "L")
            self.draw_text_label(cr, right_x + cell_width / 2 - 3, label_y, "R")
