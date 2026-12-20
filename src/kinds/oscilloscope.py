# kinds/oscilloscope.py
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


"""Oscilloscope."""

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


class OscilloscopeMixin:
    """Oscilloscope. Mixed into AuxVisualizerWindow."""

    def on_scope_time_base_changed(self, scale):

        self.scope_time_base = int(scale.get_value())

    def on_scope_trigger_changed(self, switch, param):

        self.scope_trigger = switch.get_active()

    def find_scope_trigger_index(self, samples, count):

        # A rising zero-crossing (negative sample immediately followed
        # by a positive one) close to the start of the buffer - the
        # classic oscilloscope trigger. Without this, plotting a fixed
        # window of the rolling buffer every frame would show the
        # waveform sliding/jittering left-right randomly frame to
        # frame, since successive audio chunks land at an arbitrary
        # phase relative to the display window - triggering on the
        # same point in the waveform's own cycle each time is what
        # makes a real scope's display look "locked" instead. Only
        # searches within a range that still leaves a full `count`
        # samples after the match; falls back to 0 (no trigger found -
        # silence, noise, or content with no clean zero-crossing) so
        # the trace still draws *something* rather than nothing.
        n = len(samples)
        limit = n - count

        if limit <= 0:
            return 0

        search_limit = min(limit, n // 2)

        for i in range(1, search_limit):
            if samples[i - 1] <= 0.0 and samples[i] > 0.0:
                return i

        return 0

    def draw_scope_trace(self, cr, x, y, w, h, samples, opacity, label):

        cr.set_source_rgba(1, 1, 1, 0.06)
        cr.rectangle(x, y, w, h)
        cr.fill()

        cr.set_source_rgba(*self.canvas_foreground_rgba(0.15))
        cr.move_to(x, y + h / 2)
        cr.line_to(x + w, y + h / 2)
        cr.stroke()

        n = len(samples)

        if n < 2:
            return

        count = min(self.scope_time_base, n)

        start = (
            self.find_scope_trigger_index(samples, count)
            if self.scope_trigger else max(0, n - count)
        )

        count = min(count, n - start)

        if count < 2:
            return

        cr.set_line_width(self.scope_line_width)

        if self.color_mode not in ("solid", "classic"):

            # Run-merged rainbow trace (see RAINBOW_RUN_STEPS): same
            # geometry as the per-point version - each run starts at
            # the previous run's last point - but one stroke per
            # same-color run instead of one per point. The run-key
            # arithmetic is inlined (a function call per point was
            # the loop's own biggest cost once strokes were merged).
            prev_px, prev_py = None, None
            run_key = None
            lengthwise = self.scope_gradient_direction != "vertical"
            denom = max(1, count - 1)

            for i in range(count):

                px = x + (i / (count - 1)) * w
                py = y + h / 2 - samples[start + i] * (h / 2 * 0.9)

                if lengthwise:
                    # Color by position along the trace (0..1).
                    key = i * RAINBOW_RUN_STEPS // denom
                else:
                    # Color by amplitude deviation from centre (0 = zero
                    # crossing, 1 = positive or negative peak). Reverse
                    # flips which end of the palette is at the centre.
                    level = abs(samples[start + i])
                    key = (
                        RAINBOW_RUN_STEPS if level >= 1.0
                        else int(level * RAINBOW_RUN_STEPS)
                    )

                if prev_px is None:
                    run_key = key
                    cr.set_source_rgba(
                        *self.mode_color(rainbow_run_level(key)), opacity
                    )
                    cr.move_to(px, py)
                elif key != run_key:
                    cr.stroke()
                    run_key = key
                    cr.set_source_rgba(
                        *self.mode_color(rainbow_run_level(key)), opacity
                    )
                    cr.move_to(prev_px, prev_py)
                    cr.line_to(px, py)
                else:
                    cr.line_to(px, py)

                prev_px, prev_py = px, py

            if prev_px is not None:
                cr.stroke()

        else:

            cr.set_source_rgba(
                self.color.red, self.color.green, self.color.blue, opacity
            )

            for i in range(count):

                px = x + (i / (count - 1)) * w
                py = y + h / 2 - samples[start + i] * (h / 2 * 0.9)

                if i == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)

            cr.stroke()

        if self.show_labels:
            self.draw_text_label(cr, x + 4, y + h - 4, label)

    def draw_oscilloscope(self, cr, width, height):

        self.paint_background(cr)

        margin = 10
        cell_height = (height - margin * 3) / 2

        left_samples = list(self.scope_left)
        right_samples = list(self.scope_right)

        self.draw_scope_trace(
            cr, margin, margin, width - margin * 2, cell_height,
            left_samples, 1.0, "L"
        )
        self.draw_scope_trace(
            cr, margin, margin * 2 + cell_height, width - margin * 2, cell_height,
            right_samples, 1.0, "R"
        )
