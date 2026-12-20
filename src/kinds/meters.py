# kinds/meters.py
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


"""Shared by the VU and Peak meters (and Spectrum's peak hold): colors, layouts, peak hold."""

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


class MeterMixin:
    """Shared by the VU and Peak meters (and Spectrum's peak hold): colors, layouts, peak hold. Mixed into AuxVisualizerWindow."""

    def on_peak_hold_seconds_changed(self, scale):

        self.peak_hold_seconds = scale.get_value()

    def on_peak_hold_color_changed(self, button, param):

        self.peak_hold_color = button.get_rgba()
        self.drawing_area.queue_draw()

    def on_peak_hold_changed(self, switch, param):

        self.peak_hold = switch.get_active()

    def on_peak_hold_style_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if index < 0 or index >= len(LED_PEAK_STYLE_CHOICES):
            return

        self.peak_hold_style = LED_PEAK_STYLE_CHOICES[index][0]
        self.drawing_area.queue_draw()

    def peak_hold_draw_color(self, fallback_alpha=1.0, base=None):

        # Single "Peak Color" choice (white / meter / custom / main).
        # "meter" reuses the segment's own color passed in `base`;
        # unknown legacy values (e.g. a saved "brighter"/"same"/
        # "dimmer" from before the migration) degrade to "meter".
        tint = self.peak_hold_tint

        if tint == "custom":
            color = self.peak_hold_color
            return (color.red, color.green, color.blue, color.alpha)

        if tint == "main":
            return (*palette_color("main", 1.0), fallback_alpha)

        if tint == "white":
            return (1.0, 1.0, 1.0, fallback_alpha)

        if base is not None:
            return (*base, fallback_alpha)

        return self.canvas_foreground_rgba(fallback_alpha)

    def meter_color(self, level, zones):
        """One color for a meter at `level`: Classic green/yellow/red
        zones, the Solid color, or the palette at that level."""

        if self.color_mode == "classic":
            if level > zones[1]:
                zone = (0.9, 0.2, 0.2)
            elif level > zones[0]:
                zone = (0.9, 0.8, 0.2)
            else:
                zone = (0.2, 0.8, 0.3)
            if self.color_sync > 0:
                main_level = 1.0 - level if self.reverse_colors else level
                zone = self.sync_blend(zone, palette_color("main", main_level))
            return zone

        if self.color_mode == "solid":
            return (self.color.red, self.color.green, self.color.blue)

        return self.mode_color(level)

    def set_meter_fill(self, cr, x, y, height, level, zones):
        """Source for a vertical meter bar spanning y..y+height: palettes
        run bottom -> top along the bar; Classic/Solid are one color."""

        if self.color_mode == "classic":
            # Original thresholds: the color of the zone the level is in.
            if level < zones[0]:
                zone = (0.2, 0.8, 0.3)
            elif level < zones[1]:
                zone = (0.9, 0.8, 0.2)
            else:
                zone = (0.9, 0.2, 0.2)
            if self.color_sync > 0:
                main_level = 1.0 - min(level, 1.0) if self.reverse_colors else min(level, 1.0)
                zone = self.sync_blend(zone, palette_color("main", main_level))
            cr.set_source_rgb(*zone)
            return

        if self.color_mode == "solid":
            cr.set_source_rgb(self.color.red, self.color.green, self.color.blue)
            return

        gradient = cairo.LinearGradient(0, y + height, 0, y)

        for step in range(9):
            t = step / 8
            gradient.add_color_stop_rgb(t, *self.mode_color(t))

        cr.set_source(gradient)

    def draw_meter_pair_horizontal(self, cr, width, height, draw, left, right, hold_left, hold_right):
        """Wide windows: L above R, filling left -> right. The vertical
        meter drawing is reused, turned 90 degrees."""

        margin = 8 if height >= 60 else 4
        label_width = 14 if self.show_labels else 0
        length = width - margin * 2 - label_width
        thickness = (height - margin * 3) / 2

        for row, (level, hold, name) in enumerate(((left, hold_left, "L"), (right, hold_right, "R"))):
            x0 = margin + label_width
            y0 = margin + row * (thickness + margin)

            cr.save()
            # Local bottom -> top of a vertical meter becomes left -> right.
            cr.translate(x0 + length, y0)
            cr.rotate(math.pi / 2)
            draw(cr, 0, 0, thickness, length, level, hold)
            cr.restore()

            if self.show_labels:
                self.draw_text_label(cr, margin - 1, y0 + thickness / 2 + 4, name)

    def draw_meter_pair_stacked(self, cr, width, height, draw, left, right, hold_left, hold_right):
        """Tall windows (VU needles): L above R, each full width."""

        margin = 8
        label_space = 14 if self.show_labels else 0
        cell_height = (height - margin * 3 - label_space * 2) / 2
        cell_width = width - margin * 2

        for row, (level, hold, name) in enumerate(((left, hold_left, "L"), (right, hold_right, "R"))):
            y0 = margin + row * (cell_height + label_space + margin)
            draw(cr, margin, y0, cell_width, cell_height, level, hold)

            if self.show_labels:
                self.draw_text_label(cr, width / 2 - 3, y0 + cell_height + label_space - 2, name)

    def update_peak_hold(self, current_level, hold_value, hold_time, now):

        # Jumps to a new peak the instant one arrives; otherwise holds
        # its current reading for peak_hold_seconds before falling
        # back down at peak_hold_fall_rate (never below the live
        # level) - the classic hardware "peak hold" marker, letting a
        # brief transient stay readable instead of vanishing on the
        # very next frame the way the bar's own fast-decay fill does.
        if current_level >= hold_value:
            return current_level, now

        elapsed = now - hold_time

        if elapsed < self.peak_hold_seconds:
            return hold_value, hold_time

        fallen = (elapsed - self.peak_hold_seconds) * self.peak_hold_fall_rate

        return max(current_level, hold_value - fallen), hold_time
