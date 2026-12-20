# kinds/vu.py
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


"""VU Meter."""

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


class VUMixin:
    """VU Meter. Mixed into AuxVisualizerWindow."""

    def on_vu_style_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if index < 0 or index >= len(VU_STYLE_CHOICES):
            return

        self.vu_style = VU_STYLE_CHOICES[index][0]
        self.drawing_area.queue_draw()

    def on_vu_segments_changed(self, spin):

        self.vu_segments = int(spin.get_value())
        self.drawing_area.queue_draw()

    def on_vu_height_scale_changed(self, scale):

        self.vu_height_scale = scale.get_value()
        self.drawing_area.queue_draw()

    def draw_vu_meter(self, cr, width, height):

        self.paint_background(cr)

        # RMS (average power over the chunk), not the instantaneous
        # sample peak - a real VU meter's ballistics respond to
        # average loudness, not momentary peaks. Loudly-mastered audio
        # routinely has individual samples sitting near full scale, so
        # a peak-driven meter would read yellow/red almost constantly
        # regardless of how the track actually sounds.
        # RMS reads well below 1.0 even for a full-scale, "clipping"
        # signal (a 0dBFS sine's RMS is ~0.71, and real music has a
        # bigger peak-to-average gap still) - VU_GAIN compensates so
        # normal program material still uses the meter's full visible
        # range instead of sitting permanently in the green.
        rms_left = rms(self.left) * VU_GAIN
        rms_right = rms(self.right) * VU_GAIN

        self.vu_left = max(rms_left, self.vu_left * self.decay)
        self.vu_right = max(rms_right, self.vu_right * self.decay)

        if self.peak_hold:

            now = time.monotonic()

            self.vu_hold_left, self.vu_hold_left_time = self.update_peak_hold(
                self.vu_left, self.vu_hold_left, self.vu_hold_left_time, now
            )
            self.vu_hold_right, self.vu_hold_right_time = self.update_peak_hold(
                self.vu_right, self.vu_hold_right, self.vu_hold_right_time, now
            )

        if self.vu_style == "needle":
            if height > width * 1.3:
                self.draw_meter_pair_stacked(
                    cr, width, height,
                    lambda c, x, y, w, h, level, hold: self.draw_vu_needle(c, x, y, w, h, level),
                    min(self.vu_left * self.vu_height_scale, 1.0),
                    min(self.vu_right * self.vu_height_scale, 1.0),
                    None, None
                )
                return
        elif width > height * 1.3:
            draw = self.draw_vu_led if self.vu_style == "led" else self.draw_vu_bar
            hold_left = self.vu_hold_left if self.peak_hold else None
            hold_right = self.vu_hold_right if self.peak_hold else None
            self.draw_meter_pair_horizontal(
                cr, width, height,
                lambda c, x, y, w, h, level, hold: draw(c, x, y, w, h, level, hold),
                min(self.vu_left * self.vu_height_scale, 1.0),
                min(self.vu_right * self.vu_height_scale, 1.0),
                min(hold_left * self.vu_height_scale, 1.0) if hold_left is not None else None,
                min(hold_right * self.vu_height_scale, 1.0) if hold_right is not None else None,
            )
            return

        margin = 12 if width >= 140 else 6
        label_space = 16 if self.show_labels else 0
        cell_width = (width - margin * 3) / 2
        cell_height = height - margin * 2 - label_space

        left_x = margin
        right_x = margin * 2 + cell_width

        hold_left = self.vu_hold_left if self.peak_hold else None
        hold_right = self.vu_hold_right if self.peak_hold else None

        vu_left = min(self.vu_left * self.vu_height_scale, 1.0)
        vu_right = min(self.vu_right * self.vu_height_scale, 1.0)
        vu_hold_left = min(hold_left * self.vu_height_scale, 1.0) if hold_left is not None else None
        vu_hold_right = min(hold_right * self.vu_height_scale, 1.0) if hold_right is not None else None

        if self.vu_style == "led":
            self.draw_vu_led(
                cr, left_x, margin, cell_width, cell_height, vu_left, vu_hold_left
            )
            self.draw_vu_led(
                cr, right_x, margin, cell_width, cell_height, vu_right, vu_hold_right
            )
        elif self.vu_style == "needle":
            self.draw_vu_needle(cr, left_x, margin, cell_width, cell_height, vu_left)
            self.draw_vu_needle(cr, right_x, margin, cell_width, cell_height, vu_right)
        else:
            self.draw_vu_bar(
                cr, left_x, margin, cell_width, cell_height, vu_left, vu_hold_left
            )
            self.draw_vu_bar(
                cr, right_x, margin, cell_width, cell_height, vu_right, vu_hold_right
            )

        if self.show_labels:
            label_y = margin + cell_height + label_space - 3
            self.draw_text_label(cr, left_x + cell_width / 2 - 3, label_y, "L")
            self.draw_text_label(cr, right_x + cell_width / 2 - 3, label_y, "R")

    def draw_vu_bar(self, cr, x, y, bar_width, bar_height, level, hold_level=None):

        cr.set_source_rgba(1, 1, 1, 0.15)
        cr.rectangle(x, y, bar_width, bar_height)
        cr.fill()

        filled_height = bar_height * min(level, 1.0)

        # Color Mode: Classic green/yellow/red zones (like a hardware
        # VU meter), Solid, or a palette running up the bar.
        self.set_meter_fill(cr, x, y, bar_height, level, (self.vu_yellow_zone, self.vu_red_zone))

        cr.rectangle(x, y + (bar_height - filled_height), bar_width, filled_height)
        cr.fill()

        if hold_level is not None:

            hold_y = y + bar_height * (1.0 - min(hold_level, 1.0))
            hold_color = self.meter_color(min(hold_level, 1.0), (self.vu_yellow_zone, self.vu_red_zone))

            cr.set_source_rgba(*self.peak_hold_draw_color(base=hold_color))
            cr.rectangle(x, hold_y - 2, bar_width, 2)
            cr.fill()

    def draw_vu_led(self, cr, x, y, w, h, level, hold_level=None):

        # A discrete, hardware-style meter - a fixed stack of
        # individually lit/unlit segments instead of one continuous
        # bar, same green/yellow/red zone convention as draw_vu_bar
        # (by segment position, not by the live level - a segment in
        # the red zone is drawn red whether lit or not, just dim when
        # unlit).
        segments = max(2, self.vu_segments)
        gap = min(3, h / segments / 4)
        seg_height = (h - gap * (segments - 1)) / segments
        level = min(level, 1.0)

        # The lagging hold segment - whichever segment the hold value
        # currently falls in gets an outline instead of the normal
        # lit/unlit fill, distinguishing "this is where the peak was"
        # from "this is currently lit."
        hold_segment_index = None

        if hold_level is not None:
            hold_segment_index = min(
                segments - 1, int(min(hold_level, 1.0) * segments)
            )

        for i in range(segments):

            threshold = (i + 1) / segments
            seg_y = y + h - (i + 1) * seg_height - i * gap

            color = self.meter_color(threshold, (self.vu_yellow_zone, self.vu_red_zone))

            lit = level >= threshold - 1.0 / segments

            is_hold = hold_segment_index is not None and i == hold_segment_index

            if lit:
                cr.set_source_rgb(*color)
            else:
                cr.set_source_rgba(color[0], color[1], color[2], 0.12)

            style = self.peak_hold_style

            if is_hold:
                if style == "filled":
                    cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                    cr.rectangle(x, seg_y, w, seg_height)
                    cr.fill()
                elif style == "outline":
                    cr.set_source_rgba(color[0], color[1], color[2], 0.12)
                    cr.rectangle(x, seg_y, w, seg_height)
                    cr.fill()
                    cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                    cr.set_line_width(1.5)
                    cr.rectangle(x + 0.75, seg_y + 0.75, w - 1.5, seg_height - 1.5)
                    cr.stroke()
                else:  # line — only the line is bright, the box stays dim
                    cr.set_source_rgba(color[0], color[1], color[2], 0.12)
                    cr.rectangle(x, seg_y, w, seg_height)
                    cr.fill()
                    cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                    bar_h = max(1.0, seg_height * 0.18 * self.vu_led_thickness)
                    bar_y = seg_y + (seg_height - bar_h) / 2
                    pad = 1.5
                    cr.rectangle(x + pad, bar_y, max(1, w - pad * 2), bar_h)
                    cr.fill()
            else:
                cr.rectangle(x, seg_y, w, seg_height)
                cr.fill()

    def draw_vu_needle(self, cr, x, y, w, h, level):

        # A classic analog dial gauge - needle pivots near the bottom
        # of the cell, sweeping through the top across a fixed angular
        # range as level goes 0..1, same "up is louder" convention
        # bars/LEDs use, just expressed as rotation instead of height.
        # Angles are built from "degrees tilted off straight-up" (0 =
        # pointing at 12 o'clock) rather than raw Cairo angles, purely
        # because that's a far more legible way to reason about a
        # sweep-left-to-sweep-right gauge than Cairo's own
        # positive-x-axis convention.
        cx = x + w / 2
        radius = max(4.0, min(w / 2, h) * 0.92)

        # Vertically centers the whole gauge shape (the arc above the
        # pivot, down to the pivot dot) within the cell, rather than
        # anchoring the pivot a fixed 4px above the bottom edge -
        # anchoring it left a large empty gap above the dial whenever
        # the cell's *width* (not height) was the limiting dimension
        # for radius, which is the common case at this window's
        # default aspect ratio. Reported as "the entire VU needle dial
        # is not centered" - confirmed by rendering a real cell and
        # measuring a 116px gap above the dial vs 1px below it.
        # pivot_margin mirrors the small bottom-edge margin the old
        # fixed "-4" offset used to provide.
        pivot_margin = 4.0
        cy = y + h / 2 + (radius - pivot_margin) / 2
        sweep = math.radians(55)

        level = min(level, 1.0)

        def point_at(angle_from_vertical, r):
            cairo_angle = -math.pi / 2 + angle_from_vertical
            return cx + r * math.cos(cairo_angle), cy + r * math.sin(cairo_angle)

        cr.set_line_width(2)
        cr.set_source_rgba(*self.canvas_foreground_rgba(0.25))
        cr.arc(cx, cy, radius, -math.pi / 2 - sweep, -math.pi / 2 + sweep)
        cr.stroke()

        # Red zone - the last ~15% of the sweep, same idea as the
        # bars'/LEDs' top red band.
        cr.set_source_rgba(0.9, 0.2, 0.2, 0.7)
        cr.arc(cx, cy, radius, -math.pi / 2 + sweep * 0.7, -math.pi / 2 + sweep)
        cr.stroke()

        if self.show_labels:

            for frac in (0.0, 0.5, 1.0):

                angle = -sweep + frac * 2 * sweep
                x1, y1 = point_at(angle, radius * 0.8)
                x2, y2 = point_at(angle, radius)

                cr.set_source_rgba(*self.canvas_foreground_rgba(0.5))
                cr.set_line_width(1.5)
                cr.move_to(x1, y1)
                cr.line_to(x2, y2)
                cr.stroke()

        needle_angle = -sweep + level * 2 * sweep
        tip_x, tip_y = point_at(needle_angle, radius * 0.92)

        if self.color_mode not in ("solid", "classic"):
            cr.set_source_rgb(*self.mode_color(level))
        else:
            cr.set_source_rgb(self.color.red, self.color.green, self.color.blue)

        cr.set_line_width(2.5)
        cr.move_to(cx, cy)
        cr.line_to(tip_x, tip_y)
        cr.stroke()

        cr.arc(cx, cy, 3.5, 0, 2 * math.pi)
        cr.fill()
