# kinds/waterfall.py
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


"""3D Waterfall."""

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


class WaterfallMixin:
    """3D Waterfall. Mixed into AuxVisualizerWindow."""

    def on_waterfall_color_lo_changed(self, button, param):

        self.waterfall_color_lo = button.get_rgba()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_color_hi_changed(self, button, param):

        self.waterfall_color_hi = button.get_rgba()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_color_ceiling_changed(self, scale):

        self.waterfall_color_ceiling = scale.get_value()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_palette_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if 0 <= index < len(PALETTE_CHOICES):
            self.waterfall_palette = PALETTE_CHOICES[index][0]
            self.waterfall_dirty = True
            self.drawing_area.queue_draw()

    def on_waterfall_textured_changed(self, switch, param):

        self.waterfall_textured = switch.get_active()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_height_changed(self, scale):

        self.waterfall_height_scale = scale.get_value()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_zoom_changed(self, scale):

        self.waterfall_zoom = scale.get_value()
        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_show_axes_changed(self, switch, param):

        self.waterfall_show_axes = switch.get_active()
        self.drawing_area.queue_draw()

    def on_waterfall_drag_begin(self, gesture, start_x, start_y):

        self.waterfall_rotate_start = (
            self.waterfall_azimuth, self.waterfall_elevation
        )
        self.on_view_drag_begin(gesture)

    def on_waterfall_drag_update(self, gesture, offset_x, offset_y):

        if self.view_panning:
            self.pan_drag(offset_x, offset_y)
            return

        start_azimuth, start_elevation = self.waterfall_rotate_start

        self.waterfall_azimuth = start_azimuth - math.radians(offset_x * 0.3)

        self.waterfall_elevation = max(
            math.radians(10), min(
                math.radians(85),
                start_elevation - math.radians(offset_y * 0.3)
            )
        )

        self.waterfall_dirty = True
        self.drawing_area.queue_draw()

    def on_waterfall_reset_view_clicked(self, button):

        self.reset_view()

    def on_waterfall_scroll(self, controller, dx, dy):

        # Proportional steps feel even at any zoom level.
        self.zoom_view(1.1 ** -dy)

        return True

    def update_waterfall_rows(self):

        bin_count = self.num_bars

        if len(self.spectrum_buffer) != FFT_SIZE:
            return

        now = time.monotonic()

        if now - self.last_waterfall_frame_time < WATERFALL_FRAME_INTERVAL:
            return

        self.last_waterfall_frame_time = now

        magnitudes = self.current_magnitudes()

        self.waterfall_rows.append(self.bars_from_magnitudes(magnitudes, bin_count))
        self.waterfall_append_count += 1
        self.waterfall_dirty = True

    def waterfall_color_key(self):

        lo, hi = self.waterfall_color_lo, self.waterfall_color_hi

        return (
            self.waterfall_palette, self.color_signature,
            MAIN_PALETTE_VERSION[0] if self.waterfall_palette == "main" else 0,
            (lo.red, lo.green, lo.blue), (hi.red, hi.green, hi.blue),
        )

    def waterfall_lut_color(self, level):

        if self.waterfall_palette != "gradient":
            return palette_color(self.waterfall_palette, level)
        return gradient_color(level, self.waterfall_color_lo, self.waterfall_color_hi)

    def render_waterfall_surface(self, width, height):

        self.waterfall_surface, cr = self.reuse_surface(self.waterfall_surface, width, height)

        self.paint_background(cr)

        rows = list(self.waterfall_rows)

        if len(rows) < 2:
            self.waterfall_dirty = False
            self.waterfall_colors_stale = False
            return

        row_count = len(rows)
        bin_count = len(rows[0])

        cx, cy, scale = self.fit_3d_view(
            width, height, self.waterfall_height_scale,
            self.waterfall_azimuth, self.waterfall_elevation, self.waterfall_zoom
        )

        # Each point's own Z comes from that exact (row, bin)'s own
        # level, scaled by waterfall_height_scale - 0 (the default
        # before this was added) keeps the original perfectly flat
        # plane, where magnitude reads purely as color; >0 turns it
        # into a genuine height-mapped mesh, requested directly,
        # keeping the per-cell color/texture. One projected grid of points, shared by every
        # quad that touches it (each interior point belongs to up to 4
        # neighboring cells) rather than projecting the same corner
        # repeatedly.
        if self.waterfall_palette != "gradient":
            row_colors = [
                [
                    palette_color(self.waterfall_palette, 
                        scale_level_for_color(level, self.waterfall_color_ceiling)
                    )
                    for level in levels
                ]
                for levels in rows
            ]
        else:
            row_colors = [
                [
                    gradient_color(
                        scale_level_for_color(level, self.waterfall_color_ceiling),
                        self.waterfall_color_lo, self.waterfall_color_hi
                    )
                    for level in levels
                ]
                for levels in rows
            ]

        # project_3d_point, inlined (see projection_terms).
        xs, cos_a, sin_a, cos_e, sin_e = self.projection_terms(
            bin_count, cx, cy, scale, self.waterfall_azimuth, self.waterfall_elevation
        )
        ys = self.projection_terms(row_count, cx, cy, scale, 0.0, 0.0)[0]
        screen_xs = [cx + scale * x * cos_a for x in xs]
        ry_xs = [x * sin_a for x in xs]
        height_scale = self.waterfall_height_scale
        grid = []

        for row_index in range(row_count):

            y = ys[row_index]
            x_shift = -scale * y * sin_a
            ry_y = y * cos_a
            row_points = []

            for sx, ry_x, level in zip(screen_xs, ry_xs, rows[row_index]):
                ry = ry_x + ry_y
                z = level * height_scale
                row_points.append((
                    sx + x_shift,
                    cy - scale * (ry * sin_e + z * cos_e),
                    ry * cos_e - z * sin_e,
                ))

            grid.append(row_points)

        # One quad per grid cell, each flat-shaded with its own
        # (row, bin) cell's own color - the same per-cell block-color
        # look the flat 2D Spectrogram already has, just projected
        # through a rotatable oblique camera instead of drawn straight
        # onto the canvas. Depth-sorted per quad (not per row, since a
        # flat plane's own rotation can put a far corner of one row
        # closer to the camera than a near corner of another once
        # azimuth departs from 0) - painter's algorithm.
        quads = []

        for row_index in range(row_count - 1):

            for bin_index in range(bin_count - 1):

                p1 = grid[row_index][bin_index]
                p2 = grid[row_index][bin_index + 1]
                p3 = grid[row_index + 1][bin_index + 1]
                p4 = grid[row_index + 1][bin_index]

                depth = (p1[2] + p2[2] + p3[2] + p4[2]) / 4
                color = row_colors[row_index][bin_index]

                quads.append((depth, p1, p2, p3, p4, color))

        quads.sort(key=lambda entry: entry[0])

        # No antialiasing for the cell fills specifically - adjacent
        # quads share exact corner coordinates, but AA'd edges between
        # differently-colored neighbors still leave faint seams
        # otherwise; crisp edges read as one continuous tiled surface
        # instead.
        # Fill and outline (see waterfall_textured below) are done
        # together per quad, in the same depth-sorted pass - not as
        # two full separate passes (an earlier version drew every fill
        # first, then every outline). That was wrong wherever the
        # surface has real height variation (waterfall_height_scale >
        # 0): a fill-only pass already establishes correct back-to-
        # front occlusion on its own, but a *second*, fully separate
        # outline pass runs entirely after it regardless of depth - so
        # a farther quad's outline (say, the mostly-hidden side of a
        # tall peak) could still get drawn *after*, and therefore on
        # top of, a nearer quad's already-painted fill. Reported from
        # real use as stray wireframe lines cutting across tall peaks.
        # The outline is drawn without antialiasing too: an
        # antialiased stroke per quad was about half the whole render
        # (~6 of ~12 ms per row at the default size), a crisp 1 px
        # line is ~4x cheaper and reads the same as a texture.
        textured = self.waterfall_textured
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        cr.set_line_width(1.0)

        for depth, p1, p2, p3, p4, color in quads:

            cr.move_to(p1[0], p1[1])
            cr.line_to(p2[0], p2[1])
            cr.line_to(p3[0], p3[1])
            cr.line_to(p4[0], p4[1])
            cr.close_path()

            cr.set_source_rgb(*color)

            if textured:
                cr.fill_preserve()
                cr.set_source_rgba(0, 0, 0, 0.35)
                cr.stroke()
            else:
                cr.fill()

        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)

        # Any render picks up the current colors, stale or not.
        self.waterfall_dirty = False
        self.waterfall_colors_stale = False

    def draw_waterfall(self, cr, width, height):

        self.auto_rotate_step()

        self.update_waterfall_rows()

        # Color-only staleness re-renders no faster than the row
        # cadence (see waterfall_colors_stale); everything else renders
        # immediately.
        now = time.monotonic()

        if (
            self.waterfall_dirty
            or self.waterfall_surface is None
            or self.waterfall_surface.get_width() != width
            or self.waterfall_surface.get_height() != height
            or (
                self.waterfall_colors_stale
                and now - self.waterfall_render_time >= WATERFALL_FRAME_INTERVAL
            )
        ):
            self.waterfall_render_time = now
            self.render_waterfall_surface(width, height)

        cr.set_source_surface(self.waterfall_surface, 0, 0)
        cr.paint()

        if self.waterfall_show_axes:

            cx, cy, scale = self.fit_3d_view(
                width, height, self.waterfall_height_scale,
                self.waterfall_azimuth, self.waterfall_elevation, self.waterfall_zoom
            )

            self.draw_3d_axes(
                cr, cx, cy, scale,
                self.waterfall_azimuth, self.waterfall_elevation,
                z_length=self.waterfall_height_scale, z_label="Level"
            )
