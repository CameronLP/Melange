# kinds/xy.py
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


"""X-Y Scope."""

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


class XYScopeMixin:
    """X-Y Scope. Mixed into AuxVisualizerWindow."""

    def on_xy_line_width_changed(self, scale):

        self.xy_line_width = scale.get_value()
        self.drawing_area.queue_draw()

    def format_xy_points(self, value):

        return "All" if value <= 0 else str(int(value))

    def on_xy_points_changed(self, scale):

        self.xy_points = int(scale.get_value())
        self.xy_points_value_label.set_label(self.format_xy_points(self.xy_points))
        self.drawing_area.queue_draw()

    def on_xy_curved_changed(self, switch, param):

        self.xy_curved = switch.get_active()
        self.drawing_area.queue_draw()

    def draw_xy_scope(self, cr, width, height):

        width, height = self.apply_aspect_letterbox(cr, width, height)

        cx = width / 2
        cy = height / 2
        base = min(width, height) / 2 - 8
        scale_x = base * self.scope_scale_x
        scale_y = base * self.scope_scale_y

        if self.show_labels:

            cr.set_source_rgba(*self.canvas_foreground_rgba(0.15))
            cr.set_line_width(1.0)
            cr.move_to(cx, 0)
            cr.line_to(cx, height)
            cr.stroke()
            cr.move_to(0, cy)
            cr.line_to(width, cy)
            cr.stroke()

            # L is the horizontal axis, R the vertical - same
            # convention self.left[i]/self.right[i] are actually
            # plotted with below (x from left, y from right).
            if self.xy_goniometer:
                self.draw_text_label(cr, width - 34, cy + 4, "Side")
                self.draw_text_label(cr, cx - 10, 14, "Mid")
            else:
                self.draw_text_label(cr, width - 16, cy + 4, "L")
                self.draw_text_label(cr, cx - 4, 14, "R")

        count = min(len(self.left), len(self.right))

        if count == 0:
            return

        # Points (self.xy_points, 0 = All) subsamples down to that many
        # evenly-spaced indices across the chunk instead of plotting
        # every raw sample - requested as an adjustable "number of
        # lines drawn" control. Evenly spaced (not just a stride) so
        # the last plotted sample is always the chunk's actual last
        # one, not whatever a fixed stride happens to land on.
        if 1 < self.xy_points < count:
            step = (count - 1) / (self.xy_points - 1)
            indices = [round(i * step) for i in range(self.xy_points)]
        else:
            indices = range(count)

        if self.xy_goniometer:
            # Rotated 45 degrees: mono (L = R) is vertical, out-of-phase
            # horizontal.
            k = 0.70710678
            points = [
                (cx + (self.left[i] - self.right[i]) * k * scale_x,
                 cy - (self.left[i] + self.right[i]) * k * scale_y)
                for i in indices
            ]
        else:
            points = [
                (cx + self.left[i] * scale_x, cy - self.right[i] * scale_y)
                for i in indices
            ]

        cr.set_line_width(self.xy_line_width)

        if self.color_mode not in ("solid", "classic"):
            if self.xy_curved:
                self.stroke_smooth_path_rainbow(cr, points, 0.85)
            else:
                self.stroke_straight_path_rainbow(cr, points, 0.85)
        else:
            cr.set_source_rgba(
                self.color.red, self.color.green, self.color.blue, 0.85
            )
            if self.xy_curved:
                self.stroke_smooth_path(cr, points)
            else:
                self.stroke_straight_path(cr, points)
            cr.stroke()
