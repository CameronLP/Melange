# kinds/view3d.py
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


"""Pan, zoom and rotation for the 3D/view kinds, and their projection helpers."""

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


class View3DMixin:
    """Pan, zoom and rotation for the 3D/view kinds, and their projection helpers. Mixed into AuxVisualizerWindow."""

    def update_view_cursor(self):

        if self.kind in VIEW_KINDS:
            self.drawing_area.set_cursor_from_name(
                "grabbing" if self.view_dragging else "grab"
            )

    def on_view_drag_begin(self, gesture=None):

        self.view_dragging = True

        # Shift+drag moves the scene instead of rotating it.
        state = gesture.get_current_event_state() if gesture is not None else 0
        self.view_panning = bool(state & Gdk.ModifierType.SHIFT_MASK)
        self.pan_start = self.view_pan()

        self.update_view_cursor()

    def view_pan(self):

        return (
            getattr(self, f"{self.kind}_pan_x", 0.0),
            getattr(self, f"{self.kind}_pan_y", 0.0),
        )

    def set_view_pan(self, pan_x, pan_y):

        if self.kind not in VIEW_KINDS:
            return

        # Keep at least part of the scene on screen.
        setattr(self, f"{self.kind}_pan_x", max(-0.9, min(0.9, pan_x)))
        setattr(self, f"{self.kind}_pan_y", max(-0.9, min(0.9, pan_y)))
        self.view_changed()

    def pan_drag(self, offset_x, offset_y):

        width = max(1, self.drawing_area.get_width())
        height = max(1, self.drawing_area.get_height())
        self.set_view_pan(self.pan_start[0] + offset_x / width, self.pan_start[1] + offset_y / height)

    def center_view(self):

        self.set_view_pan(0.0, 0.0)

    def on_view_drag_end(self, *args):

        self.view_dragging = False
        self.view_panning = False
        self.last_auto_rotate_time = None
        self.update_view_cursor()
        self.schedule_save()

    def view_changed(self):

        self.waterfall_dirty = True

        if self.zoom_scale is not None:
            zoom = getattr(self, f"{self.kind}_zoom")
            if abs(self.zoom_scale.get_value() - zoom) > 1e-6:
                self.zoom_scale.set_value(zoom)

        self.drawing_area.queue_draw()
        self.schedule_save()

    def zoom_view(self, factor):

        if self.kind not in VIEW_KINDS:
            return

        name = f"{self.kind}_zoom"
        setattr(self, name, max(0.4, min(3.0, getattr(self, name) * factor)))
        self.view_changed()

    def rotate_view(self, d_azimuth, d_elevation):

        if self.kind not in VIEW_KINDS:
            return

        low = math.radians(10 if self.kind == "waterfall" else -10)
        setattr(self, f"{self.kind}_azimuth", getattr(self, f"{self.kind}_azimuth") + d_azimuth)
        setattr(
            self, f"{self.kind}_elevation",
            max(low, min(math.radians(85), getattr(self, f"{self.kind}_elevation") + d_elevation))
        )
        self.view_changed()

    def reset_view(self):

        if self.kind not in VIEW_KINDS:
            return

        azimuth, elevation = VIEW_DEFAULTS[self.kind]
        setattr(self, f"{self.kind}_azimuth", math.radians(azimuth))
        setattr(self, f"{self.kind}_elevation", math.radians(elevation))
        setattr(self, f"{self.kind}_zoom", 1.0)
        setattr(self, f"{self.kind}_pan_x", 0.0)
        setattr(self, f"{self.kind}_pan_y", 0.0)
        self.view_changed()

    def auto_rotate_step(self):

        if not getattr(self, f"{self.kind}_auto_rotate", False) or self.view_dragging:
            self.last_auto_rotate_time = None
            return

        now = time.monotonic()

        if self.last_auto_rotate_time is not None:
            dt = min(0.1, now - self.last_auto_rotate_time)
            name = f"{self.kind}_azimuth"
            speed = getattr(self, f"{self.kind}_rotate_speed")
            direction = getattr(self, f"{self.kind}_rotate_direction", 1)
            old = getattr(self, name)
            new = old + math.radians(speed * dt * direction)
            setattr(self, name, new)
            # Only re-render when the angle changed enough to matter
            # (about 1/4 degree visually).
            if abs(new - old) > 0.004:
                self.waterfall_dirty = True

        self.last_auto_rotate_time = now

    def fit_3d_view(self, width, height, z_max, azimuth, elevation, zoom):
        """(cx, cy, scale) that fit the whole -1..1 x -1..1 x 0..z_max box
        (plus room for the axis labels) in the window at this angle, so
        the top of the Z axis isn't cut off. Zoom > 1 still goes past."""

        xs, ys = [], []
        for x in (-1.0, 1.0):
            for y in (-1.0, 1.0):
                for z in (0.0, max(0.05, z_max) * 1.15):
                    px, py, _ = self.project_3d_point(x, y, z, 0.0, 0.0, 1.0, azimuth, elevation)
                    xs.append(px)
                    ys.append(py)

        margin = 18
        box_w = max(1e-6, max(xs) - min(xs))
        box_h = max(1e-6, max(ys) - min(ys))
        scale = min((width - margin * 2) / box_w, (height - margin * 2) / box_h) * zoom

        pan_x, pan_y = self.view_pan()
        cx = width / 2 - (min(xs) + max(xs)) / 2 * scale + pan_x * width
        cy = height / 2 - (min(ys) + max(ys)) / 2 * scale + pan_y * height

        return cx, cy, scale

    @staticmethod
    def reuse_surface(surface, width, height):
        """(surface, context) for a fresh, fully transparent ARGB32
        image of this size - the existing one cleared if its size still
        matches. The 3D kinds re-render ~12 times a second; allocating
        (and page-faulting in) a new window-sized image every time was
        pure churn."""

        width, height = max(1, width), max(1, height)

        if (
            surface is not None
            and surface.get_width() == width
            and surface.get_height() == height
        ):
            cr = cairo.Context(surface)
            cr.set_operator(cairo.OPERATOR_CLEAR)
            cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
            return surface, cr

        if surface is not None:
            surface.finish()

        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)

        return surface, cairo.Context(surface)

    @staticmethod
    def projection_terms(count, cx, cy, scale, azimuth, elevation):
        """Per-axis-position terms of project_3d_point, for projecting
        a whole count x count-style grid without a method call per
        point. The projection is linear (no perspective divide), so
        for grid coordinate u = (i / (count - 1) - 0.5) * 2:

            screen_x = cx + scale * (x * cos_a - y * sin_a)
            ry       = x * sin_a + y * cos_a
            screen_y = cy - scale * (ry * sin_e + z * cos_e)
            depth    = ry * cos_e - z * sin_e

        Returns (us, cos_a, sin_a, cos_e, sin_e): the grid coordinates
        and the trig, for callers to combine inline."""

        us = [(i / max(1, count - 1) - 0.5) * 2 for i in range(count)]

        return (
            us,
            math.cos(azimuth), math.sin(azimuth),
            math.cos(elevation), math.sin(elevation),
        )

    def project_3d_point(self, x, y, z, cx, cy, scale, azimuth, elevation):

        # A simple oblique/orthographic (not perspective-correct) 3D
        # projection, used by the "3D" aux window kind (Waterfall) -
        # each window keeps its own azimuth/elevation state (drag-to-
        # rotate, see on_waterfall_drag_update) and passes it in
        # explicitly rather than this method reading a single shared
        # self.azimuth/elevation, since more than one such window can
        # be open at once. Azimuth rotates around the
        # vertical (height) axis, elevation then tilts the camera to
        # look down at the result. No perspective divide - appropriate
        # for a stylized look (the same family of technique classic
        # ridgeline/mountain-range waterfall displays and simple
        # wireframe screensavers both use), and far cheaper per point
        # than a real perspective pipeline would be. Returns the
        # projected screen position plus a rotated depth value used
        # purely for back-to-front painter's-algorithm sorting, not
        # for the projection itself.
        # Called once per projected point (~1M times per 30s with the
        # 3D kinds open) but the camera angles only change on drag, so
        # the trig is remembered for the last angles seen.
        trig = self._projection_trig

        if trig[0] != azimuth or trig[1] != elevation:
            trig = self._projection_trig = (
                azimuth, elevation,
                math.cos(azimuth), math.sin(azimuth),
                math.cos(elevation), math.sin(elevation),
            )

        _, _, cos_a, sin_a, cos_e, sin_e = trig

        rx = x * cos_a - y * sin_a
        ry = x * sin_a + y * cos_a

        depth = ry * cos_e - z * sin_e
        rz = ry * sin_e + z * cos_e

        return (cx + rx * scale, cy - rz * scale, depth)

    def draw_3d_axes(
        self, cr, cx, cy, scale, azimuth, elevation, z_length, z_label
    ):

        # Fixed reference lines - always drawn fresh onto the visible
        # frame, never baked into a cached render surface, same
        # reasoning Vector Scope's own axis crosshair already uses:
        # these are reference marks, not part of the signal being
        # displayed, so there's nothing to gain from caching them and
        # every reason not to (they'd have to be excluded/redrawn on
        # top of the cache regardless). Origin at the "quietest,
        # oldest, lowest-frequency" corner rather than the center, so
        # the three axes read as a single connected corner frame
        # instead of three lines crossing through the middle of the
        # data.
        origin = self.project_3d_point(-1, -1, 0, cx, cy, scale, azimuth, elevation)
        freq_end = self.project_3d_point(1, -1, 0, cx, cy, scale, azimuth, elevation)
        time_end = self.project_3d_point(-1, 1, 0, cx, cy, scale, azimuth, elevation)

        cr.set_source_rgba(*self.canvas_foreground_rgba(0.4))
        cr.set_line_width(1.2)

        cr.move_to(origin[0], origin[1])
        cr.line_to(freq_end[0], freq_end[1])
        cr.stroke()

        cr.move_to(origin[0], origin[1])
        cr.line_to(time_end[0], time_end[1])
        cr.stroke()

        self.draw_text_label(cr, freq_end[0] - 24, freq_end[1] + 4, "Freq")
        self.draw_text_label(cr, time_end[0] + 4, time_end[1], "Time")

        if z_length > 0:

            height_end = self.project_3d_point(
                -1, -1, z_length, cx, cy, scale, azimuth, elevation
            )

            cr.move_to(origin[0], origin[1])
            cr.line_to(height_end[0], height_end[1])
            cr.stroke()

            self.draw_text_label(cr, height_end[0] + 4, height_end[1], z_label)
