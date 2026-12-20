# kinds/spectrogram.py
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


"""Spectrogram."""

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


class SpectrogramMixin:
    """Spectrogram. Mixed into AuxVisualizerWindow."""

    def on_spectrogram_vertical_changed(self, switch, param):

        self.spectrogram_vertical = switch.get_active()
        self.drawing_area.queue_draw()

    def on_spectrogram_speed_changed(self, scale):

        self.spectrogram_speed = scale.get_value()

    def on_spectrogram_color_lo_changed(self, button, param):

        self.spectrogram_color_lo = button.get_rgba()
        self.drawing_area.queue_draw()

    def on_spectrogram_color_hi_changed(self, button, param):

        self.spectrogram_color_hi = button.get_rgba()
        self.drawing_area.queue_draw()

    def on_spectrogram_color_ceiling_changed(self, scale):

        self.spectrogram_color_ceiling = scale.get_value()
        self.drawing_area.queue_draw()

    def on_spectrogram_palette_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if 0 <= index < len(PALETTE_CHOICES):
            self.spectrogram_palette = PALETTE_CHOICES[index][0]
            self.drawing_area.queue_draw()

    def update_spectrogram_columns(self):

        bin_count = self.num_bars

        if len(self.spectrum_buffer) != FFT_SIZE:
            return

        now = time.monotonic()

        if (
            now - self.last_spectrogram_frame_time
            < SPECTROGRAM_FRAME_INTERVAL / self.spectrogram_speed
        ):
            return

        self.last_spectrogram_frame_time = now

        magnitudes = self.current_magnitudes()

        self.spectrogram_append_count += 1
        self.spectrogram_columns.append(
            self.bars_from_magnitudes(magnitudes, bin_count)
        )

    def spectrogram_color_key(self):

        lo, hi = self.spectrogram_color_lo, self.spectrogram_color_hi

        return (
            self.num_bars, self.spectrogram_palette,
            self.color_signature,
            MAIN_PALETTE_VERSION[0] if self.spectrogram_palette == "main" else 0,
            self.spectrogram_color_ceiling,
            (lo.red, lo.green, lo.blue), (hi.red, hi.green, hi.blue),
        )

    def spectrogram_lut_color(self, level):

        if self.spectrogram_palette != "gradient":
            return palette_color(self.spectrogram_palette, level)
        return gradient_color(level, self.spectrogram_color_lo, self.spectrogram_color_hi)

    def spectrogram_pixel_table(self):

        # 256 precomputed BGRA pixels (cairo ARGB32, little-endian),
        # one per quantized color level, for the current palette/colors.
        table = []

        for i in range(256):

            level = i / 255

            if self.spectrogram_palette != "gradient":
                r, g, b = palette_color(self.spectrogram_palette, level)
            else:
                r, g, b = gradient_color(
                    level, self.spectrogram_color_lo, self.spectrogram_color_hi
                )

            table.append(bytes((
                int(b * 255 + 0.5), int(g * 255 + 0.5), int(r * 255 + 0.5), 255
            )))

        return table

    def write_spectrogram_column(self, data, stride, x, levels):

        bin_count = self.num_bars
        ceiling = max(0.05, self.spectrogram_color_ceiling)
        table = self.spectrogram_pixel_table_cache
        offset = x * 4

        for row_index in range(min(bin_count, len(levels))):

            scaled = levels[row_index] / ceiling
            index = 255 if scaled >= 1.0 else (0 if scaled <= 0.0 else int(scaled * 255 + 0.5))

            # Row 0 (lowest frequency) at the bottom of the image.
            start = (bin_count - 1 - row_index) * stride + offset
            data[start:start + 4] = table[index]

    def update_spectrogram_image(self):

        # One pixel per (column, frequency bin) cell, in a cached
        # SPECTROGRAM_COLUMNS x num_bars image (newest column at the
        # right edge, unfilled columns transparent), scaled up to the
        # window when drawn. Previously every draw re-filled every
        # cell as its own Cairo rectangle - ~12,800 fills per frame at
        # the default 64 bars, even though only one new column had
        # arrived. Now a new column just scrolls the image left by a
        # pixel and writes that one column; the full rebuild only
        # happens when a setting that changes the colors or bar count
        # does.
        key = self.spectrogram_color_key()
        new_columns = self.spectrogram_append_count - self.spectrogram_image_appends
        surface = self.spectrogram_image

        if surface is None or key != self.spectrogram_image_key:

            if surface is not None:
                surface.finish()
            surface = cairo.ImageSurface(
                cairo.FORMAT_ARGB32, SPECTROGRAM_COLUMNS, max(1, self.num_bars)
            )
            self.spectrogram_image = surface
            self.spectrogram_image_key = key
            self.spectrogram_pixel_table_cache = self.spectrogram_pixel_table()
            new_columns = len(self.spectrogram_columns)

        if new_columns <= 0:
            return surface

        new_columns = min(new_columns, SPECTROGRAM_COLUMNS)

        surface.flush()
        data = surface.get_data()
        stride = surface.get_stride()
        row_bytes = SPECTROGRAM_COLUMNS * 4
        shift = new_columns * 4

        for y in range(surface.get_height()):
            start = y * stride
            data[start:start + row_bytes - shift] = data[start + shift:start + row_bytes]

        recent = list(self.spectrogram_columns)[-new_columns:]
        first_x = SPECTROGRAM_COLUMNS - len(recent)

        for offset, levels in enumerate(recent):
            self.write_spectrogram_column(data, stride, first_x + offset, levels)

        surface.mark_dirty()
        self.spectrogram_image_appends = self.spectrogram_append_count

        return surface

    def render_spectrogram(self, cr, width, height):

        if not self.spectrogram_columns:
            return

        surface = self.update_spectrogram_image()
        bin_count = max(1, self.num_bars)

        cr.save()

        if self.spectrogram_vertical:
            # Time runs top-to-bottom instead of left-to-right - newest
            # row at the top, scrolling downward, the usual convention
            # for a vertically-oriented waterfall (e.g. SDR receiver
            # software) - and frequency runs left-to-right, low at the
            # left. Image x (time, newest at the right) maps to screen
            # y (newest at the top); image y (frequency, low at the
            # bottom) maps to screen x (low at the left).
            column_width = width / bin_count
            row_height = height / SPECTROGRAM_COLUMNS
            cr.transform(cairo.Matrix(
                0, -row_height, -column_width, 0, width, height
            ))
        else:
            # Newest column at the right edge, low frequencies at the
            # bottom - same up-is-higher convention as Spectrum's bars.
            cr.scale(width / SPECTROGRAM_COLUMNS, height / bin_count)

        pattern = cairo.SurfacePattern(surface)
        # Crisp cell blocks, matching the old per-rectangle look,
        # rather than blurring between cells.
        pattern.set_filter(cairo.FILTER_NEAREST)
        cr.set_source(pattern)
        cr.rectangle(0, 0, SPECTROGRAM_COLUMNS, bin_count)
        cr.fill()

        cr.restore()

    def draw_spectrogram_labels(self, cr, width, height):

        bin_count = self.num_bars
        last_end = -1e9
        last_y = 1e9

        if self.spectrogram_vertical:

            column_width = width / bin_count

            for freq, label in ((100, "100Hz"), (1000, "1kHz"), (10000, "10kHz")):

                index = self.bar_index_for_frequency(freq, bin_count)


                if index is None:

                    continue
                x = index * column_width

                x = min(x + 2, width - self.label_width(cr, label) - 3)
                if x < last_end + 6:
                    continue
                last_end = x + self.label_width(cr, label)
                self.draw_text_label(cr, x, 14, label)

        else:

            row_height = height / bin_count

            for freq, label in ((100, "100Hz"), (1000, "1kHz"), (10000, "10kHz")):

                index = self.bar_index_for_frequency(freq, bin_count)


                if index is None:

                    continue
                y = height - (index + 1) * row_height

                y = max(14, min(y + row_height - 3, height - 3))
                if y > last_y - 14:
                    continue
                last_y = y
                self.draw_text_label(cr, 4, y, label)
