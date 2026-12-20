# kinds/spectrum.py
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


"""Spectrum (and the frequency labels and bar mapping the spectral kinds share)."""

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


class SpectrumMixin:
    """Spectrum (and the frequency labels and bar mapping the spectral kinds share). Mixed into AuxVisualizerWindow."""

    def on_bars_changed(self, spin):

        self.num_bars = int(spin.get_value())
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_spectrum_height_scale_changed(self, scale):

        self.spectrum_height_scale = scale.get_value()

    def on_spectrum_style_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if 0 <= index < len(SPECTRUM_STYLE_CHOICES):
            self.spectrum_style = SPECTRUM_STYLE_CHOICES[index][0]
            led_row = getattr(self, "spectrum_led_segments_row", None)
            if led_row is not None:
                led_row.set_sensitive(self.spectrum_style == "led")
            zone_row = getattr(self, "spectrum_zone_row", None)
            if zone_row is not None:
                zone_row.set_sensitive(self.spectrum_style == "led")
            self.drawing_area.queue_draw()

    def on_spectrum_gradient_direction_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if 0 <= index < len(SPECTRUM_GRADIENT_CHOICES):
            self.spectrum_gradient_direction = SPECTRUM_GRADIENT_CHOICES[index][0]
            self.drawing_area.queue_draw()

    def on_spectrum_led_segments_changed(self, spin):

        self.spectrum_led_segments = int(spin.get_value())
        self.drawing_area.queue_draw()

    def update_spectrum_levels(self):

        bar_count = self.num_bars

        if len(self.bar_levels) != bar_count:
            self.bar_levels = [0.0] * bar_count

        if len(self.spectrum_bar_holds) != bar_count:
            self.spectrum_bar_holds = [0.0] * bar_count
            self.spectrum_bar_hold_times = [0.0] * bar_count

        if len(self.spectrum_buffer) == FFT_SIZE:

            magnitudes = self.current_magnitudes()

            new_levels = self.bars_from_magnitudes(magnitudes, bar_count)

            for i in range(bar_count):
                self.bar_levels[i] = max(
                    new_levels[i], self.bar_levels[i] * self.decay
                )

            if self.peak_hold:

                # A small lagging cap above each bar - jumps to a new
                # peak instantly, lingers, then falls back down on its
                # own, same update_peak_hold logic the Peak Meter
                # already uses (its own peak-hold marker), just run
                # once per bar here instead of once per channel.
                now = time.monotonic()

                for i in range(bar_count):
                    self.spectrum_bar_holds[i], self.spectrum_bar_hold_times[i] = (
                        self.update_peak_hold(
                            self.bar_levels[i],
                            self.spectrum_bar_holds[i],
                            self.spectrum_bar_hold_times[i],
                            now
                        )
                    )

    def spectrum_bar_layout(self, width, bar_count):
        """(margin, gap, bar_width) that always fit the width - the gap
        shrinks with the space per bar instead of a fixed 3px."""

        margin = 8 if width >= 160 else 3
        area = max(1.0, width - margin * 2)
        gap = min(3.0, area * 0.25 / max(1, bar_count))
        bar_width = (area - gap * (bar_count - 1)) / max(1, bar_count)

        return margin, gap, bar_width

    def render_spectrum_bars(self, cr, width, height):

        bar_count = self.num_bars
        margin, gap, bar_width = self.spectrum_bar_layout(width, bar_count)
        bar_height = height - margin * 2

        rainbow = self.color_mode not in ("solid", "classic")

        if not rainbow:
            cr.set_source_rgb(self.color.red, self.color.green, self.color.blue)

        for i, level in enumerate(self.bar_levels):

            x = margin + i * (bar_width + gap)
            filled = bar_height * min(level, 1.0) * self.spectrum_height_scale

            if rainbow:
                if self.spectrum_gradient_direction == "vertical":
                    # Palette mapped to height inside each bar.
                    gradient = cairo.LinearGradient(0, margin + bar_height, 0, margin)
                    for step in range(9):
                        t = step / 8
                        gradient.add_color_stop_rgb(t, *self.mode_color(t))
                    cr.set_source(gradient)
                else:
                    # Classic lengthwise: one fixed hue per bar.
                    cr.set_source_rgb(*self.mode_color(i / max(1, bar_count - 1)))

            cr.rectangle(x, margin + (bar_height - filled), bar_width, filled)
            cr.fill()

            if self.peak_hold and i < len(self.spectrum_bar_holds):

                hold_height = (
                    bar_height * min(self.spectrum_bar_holds[i], 1.0)
                    * self.spectrum_height_scale
                )
                hold_y = margin + (bar_height - hold_height)
                if rainbow:
                    if self.spectrum_gradient_direction == "vertical":
                        hold_level_frac = min(self.spectrum_bar_holds[i], 1.0) * self.spectrum_height_scale
                        bar_color = self.mode_color(min(hold_level_frac, 1.0))
                    else:
                        bar_color = self.mode_color(i / max(1, bar_count - 1))
                else:
                    bar_color = (self.color.red, self.color.green, self.color.blue)

                cr.set_source_rgba(*self.peak_hold_draw_color(base=bar_color))
                cr.rectangle(x, hold_y - 2, bar_width, 2)
                cr.fill()

                if not rainbow:
                    cr.set_source_rgb(self.color.red, self.color.green, self.color.blue)

    def render_spectrum_led(self, cr, width, height):

        # A discrete, hardware-style meter - the same segment logic as
        # draw_vu_led, just per-bar across the spectrum instead of
        # a single VU meter column.
        bar_count = self.num_bars
        margin, gap, bar_width = self.spectrum_bar_layout(width, bar_count)
        bar_height = height - margin * 2

        segments = max(2, self.spectrum_led_segments)
        seg_gap = min(3, bar_height / segments / 4)
        seg_height = (bar_height - seg_gap * (segments - 1)) / segments

        rainbow = self.color_mode not in ("solid", "classic")

        # Colors are computed once per frame, not once per (bar,
        # segment): lengthwise gives every segment of a bar the same
        # color (one per bar), and otherwise meter_color depends only
        # on the segment's threshold, not the bar (one per segment).
        # Per-segment calls profiled as ~674 color_mode/meter_color
        # invocations per frame - the LED style's biggest Python cost
        # (see docs/mini-viz-cpu-efficiency.md).
        lengthwise = rainbow and self.spectrum_gradient_direction == "lengthwise"

        if lengthwise:
            bar_colors = [
                self.mode_color(i / max(1, bar_count - 1))
                for i in range(bar_count)
            ]
        else:
            zones = (self.spectrum_yellow_zone, self.spectrum_red_zone)
            seg_colors = [
                self.meter_color((s + 1) / segments, zones)
                for s in range(segments)
            ]

        for i, level in enumerate(self.bar_levels):

            x = margin + i * (bar_width + gap)
            level = min(level, 1.0) * self.spectrum_height_scale

            hold_segment_index = None

            if self.peak_hold and i < len(self.spectrum_bar_holds):
                hold = min(self.spectrum_bar_holds[i] * self.spectrum_height_scale, 1.0)
                hold_segment_index = min(
                    segments - 1, int(hold * segments)
                )

            for s in range(segments):

                threshold = (s + 1) / segments
                seg_y = margin + bar_height - (s + 1) * seg_height - s * seg_gap

                if lengthwise:
                    color = (
                        bar_colors[i] if i < len(bar_colors)
                        else self.mode_color(1.0)
                    )
                else:
                    color = seg_colors[s]

                lit = level >= threshold - 1.0 / segments

                is_hold = hold_segment_index is not None and s == hold_segment_index

                if lit:
                    cr.set_source_rgb(*color)
                else:
                    cr.set_source_rgba(color[0], color[1], color[2], 0.12)

                style = self.peak_hold_style

                if is_hold:
                    if style == "filled":
                        cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                        cr.rectangle(x, seg_y, bar_width, seg_height)
                        cr.fill()
                    elif style == "outline":
                        cr.set_source_rgba(color[0], color[1], color[2], 0.12)
                        cr.rectangle(x, seg_y, bar_width, seg_height)
                        cr.fill()
                        cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                        cr.set_line_width(1.5)
                        cr.rectangle(
                            x + 0.75, seg_y + 0.75,
                            bar_width - 1.5, seg_height - 1.5
                        )
                        cr.stroke()
                    else:  # line — only the line is bright, the box stays dim
                        cr.set_source_rgba(color[0], color[1], color[2], 0.12)
                        cr.rectangle(x, seg_y, bar_width, seg_height)
                        cr.fill()
                        cr.set_source_rgba(*self.peak_hold_draw_color(0.9, base=color))
                        bar_h = max(1.0, seg_height * 0.18 * self.spectrum_led_thickness)
                        bar_y = seg_y + (seg_height - bar_h) / 2
                        pad = 1.5
                        cr.rectangle(x + pad, bar_y, max(1, bar_width - pad * 2), bar_h)
                        cr.fill()
                else:
                    cr.rectangle(x, seg_y, bar_width, seg_height)
                    cr.fill()

    def render_spectrum_smooth(self, cr, width, height):

        # A continuous curve through the same per-bar levels
        # render_spectrum_bars uses, instead of discrete rectangles -
        # a Catmull-Rom spline (converted to Cairo's own cubic Bezier
        # curve_to, which is what Cairo actually has) through each
        # bar's own (x, level) point, one bar-center apart, rather
        # than straight lines between them - what makes this read as
        # genuinely smooth rather than just "the same bars with their
        # corners connected."
        bar_count = self.num_bars
        margin = self.spectrum_bar_layout(width, bar_count)[0]
        inner_width = width - margin * 2
        bar_height = height - margin * 2
        baseline_y = margin + bar_height

        if bar_count < 2 or len(self.bar_levels) < 2:
            return

        points = []

        for i, level in enumerate(self.bar_levels):

            x = margin + inner_width * (i / (bar_count - 1))
            y = baseline_y - bar_height * min(level, 1.0) * self.spectrum_height_scale
            points.append((x, y))

        cr.move_to(points[0][0], points[0][1])

        for i in range(len(points) - 1):

            p0 = points[i - 1] if i > 0 else points[i]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[i + 2] if i + 2 < len(points) else points[i + 1]

            # Standard Catmull-Rom -> cubic Bezier control point
            # conversion (each segment's tangent estimated from its
            # neighbors on either side).
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = p1[1] + (p2[1] - p0[1]) / 6.0
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = p2[1] - (p3[1] - p1[1]) / 6.0

            cr.curve_to(c1x, c1y, c2x, c2y, p2[0], p2[1])

        cr.line_to(points[-1][0], baseline_y)
        cr.line_to(points[0][0], baseline_y)
        cr.close_path()

        if self.color_mode not in ("solid", "classic"):

            # Rainbow gradient fill. Direction follows the user's
            # preference: vertical (height-mapped) or lengthwise
            # (left-to-right across the frequency axis).
            if self.spectrum_gradient_direction == "vertical":
                gradient = cairo.LinearGradient(0, baseline_y, 0, margin)
            else:
                gradient = cairo.LinearGradient(margin, 0, margin + inner_width, 0)

            stops = 8

            for s in range(stops + 1):
                t = s / stops
                gradient.add_color_stop_rgb(t, *self.mode_color(t))

            cr.set_source(gradient)

        else:
            cr.set_source_rgba(
                self.color.red, self.color.green, self.color.blue, 0.85
            )

        cr.fill_preserve()

        cr.set_source_rgba(1, 1, 1, 0.3)
        cr.set_line_width(1.2)
        cr.stroke()

        if self.peak_hold:

            for i, hold in enumerate(self.spectrum_bar_holds):

                if i >= bar_count:
                    break

                x = margin + inner_width * (i / (bar_count - 1))
                y = baseline_y - bar_height * min(hold, 1.0) * self.spectrum_height_scale
                if self.color_mode not in ("solid", "classic"):
                    if self.spectrum_gradient_direction == "vertical":
                        hold_frac = min(hold, 1.0) * self.spectrum_height_scale
                        bar_color = self.mode_color(min(hold_frac, 1.0))
                    else:
                        bar_color = self.mode_color(i / max(1, bar_count - 1))
                else:
                    bar_color = (self.color.red, self.color.green, self.color.blue)

                cr.set_source_rgba(*self.peak_hold_draw_color(0.8, base=bar_color))
                cr.rectangle(x - 3, y - 1, 6, 2)
                cr.fill()

    def draw_frequency_labels(self, cr, width, height):

        if self.kind == "spectrum":
            self.draw_spectrum_labels(cr, width, height)
        elif self.kind == "spectrogram":
            self.draw_spectrogram_labels(cr, width, height)

    def draw_spectrum_labels(self, cr, width, height):

        bar_count = self.num_bars
        margin, gap, bar_width = self.spectrum_bar_layout(width, bar_count)
        smooth = self.spectrum_style == "smooth"
        inner_width = width - margin * 2
        last_end = -1e9

        for freq, label in ((100, "100Hz"), (1000, "1kHz"), (10000, "10kHz")):

            index = self.bar_index_for_frequency(freq, bar_count)

            if index is None:
                continue

            if smooth and bar_count > 1:
                x = margin + inner_width * index / (bar_count - 1)
            else:
                x = margin + index * (bar_width + gap)

            text_width = self.label_width(cr, label)
            x = max(2, min(x, width - text_width - 3))

            # Skip a label that would collide with the previous one.
            if x < last_end + 6:
                continue

            last_end = x + text_width
            self.draw_text_label(cr, x, height - 4, label)

    def bar_index_for_frequency(self, freq, bar_count):

        # Inverse of the log-spaced mapping in bars_from_magnitudes -
        # which bar/row a given reference frequency (100Hz, 1kHz, ...)
        # falls into, for labeling.
        min_freq = self.freq_min
        max_freq = max(self.freq_max, self.freq_min * 2)

        # Outside the shown range: no label for it.
        if freq < min_freq or freq > max_freq:
            return None

        ratio = max_freq / min_freq
        index = bar_count * math.log(freq / min_freq) / math.log(ratio)

        return max(0, min(bar_count - 1, int(index)))

    def bars_from_magnitudes(self, magnitudes, bar_count):

        # Log-spaced bins (20Hz-Nyquist) rather than linear - an
        # audio spectrum is perceived logarithmically, so linear
        # binning would crush almost the entire display into the
        # lowest handful of bars and leave the rest empty.
        min_freq = self.freq_min
        max_freq = max(self.freq_max, self.freq_min * 2)
        bin_hz = SAMPLE_RATE / FFT_SIZE

        bars = []

        for i in range(bar_count):

            f_lo = min_freq * (max_freq / min_freq) ** (i / bar_count)
            f_hi = min_freq * (max_freq / min_freq) ** ((i + 1) / bar_count)

            bin_lo = max(0, int(f_lo / bin_hz))
            bin_hi = max(bin_lo + 1, int(f_hi / bin_hz))
            bin_hi = min(bin_hi, len(magnitudes))

            if bin_lo >= len(magnitudes):
                bars.append(0.0)
                continue

            # Empirical scale (FFT_SIZE/4, from a Hann-windowed
            # full-scale sine's peak-bin magnitude) so a loud tone
            # reads close to a full bar rather than needing per-track
            # calibration; sqrt compresses the range so quieter
            # content still shows some motion instead of sitting near
            # zero.
            peak = max(magnitudes[bin_lo:bin_hi])
            bars.append(math.sqrt(min(peak / (FFT_SIZE / 4), 1.0)))

        return bars
