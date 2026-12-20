# kinds/scopes.py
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


"""Shared by the Oscilloscope, X-Y Scope and Vector Scope: aspect ratio, scale, smooth strokes."""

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


class ScopeMixin:
    """Shared by the Oscilloscope, X-Y Scope and Vector Scope: aspect ratio, scale, smooth strokes. Mixed into AuxVisualizerWindow."""

    def on_maintain_aspect_ratio_changed(self, switch, param):

        self.maintain_aspect_ratio = switch.get_active()
        self.drawing_area.queue_draw()
        self.schedule_square_snap()

    def schedule_square_snap(self, *args):

        if self.kind not in ("xy", "vectorscope"):
            return

        if self.square_timer is not None:
            GLib.source_remove(self.square_timer)

        self.square_timer = GLib.timeout_add(self.SQUARE_SNAP_DELAY_MS, self.snap_square)

    def snap_square(self):

        self.square_timer = None

        if not self.maintain_aspect_ratio or self.is_maximized() or self.is_fullscreen():
            return False

        surface = self.get_surface()
        if surface is not None and isinstance(surface, Gdk.Toplevel):
            tiled = Gdk.ToplevelState.TILED
            if surface.get_state() & tiled:
                return False

        width, height = self.get_default_size()

        if width <= 0 or height <= 0 or abs(width - height) <= 2:
            self.last_square_side = max(width, height)
            return False

        # Follow whichever side the user changed most.
        last = self.last_square_side or min(width, height)
        side = width if abs(width - last) >= abs(height - last) else height
        side = max(side, AUX_MIN_WIDTH, AUX_MIN_HEIGHT)

        self.last_square_side = side
        self.set_default_size(side, side)

        return False

    def format_scope_zoom(self, value):

        return f"{value:.2f}x"

    def on_scope_scale_x_changed(self, scale):

        self.scope_scale_x = scale.get_value()
        self.scope_scale_x_value_label.set_label(self.format_scope_zoom(self.scope_scale_x))
        if hasattr(self, "drawing_area"):
            self.drawing_area.queue_draw()

    def on_scope_scale_y_changed(self, scale):

        self.scope_scale_y = scale.get_value()
        self.scope_scale_y_value_label.set_label(self.format_scope_zoom(self.scope_scale_y))
        if hasattr(self, "drawing_area"):
            self.drawing_area.queue_draw()

    # Always paints the real background across the *full* canvas
    # first (so the caller never needs its own separate background
    # paint), then - only when Equal Aspect Ratio is on - confines the
    # rest of drawing to a centered square inscribed in whatever
    # rectangle the drawing area actually is, by translating cr so
    # (0,0) becomes that square's own top-left corner. Any leftover
    # strip on the long axis just reads as a plain margin, since it's
    # the same background color, not a visibly different letterbox
    # bar. Callers should treat the returned width/height as the
    # entire canvas from that point on; a no-op beyond the background
    # paint (original width/height, no translation) when the setting
    # is off.
    def apply_aspect_letterbox(self, cr, width, height):

        self.paint_background(cr)

        if not self.maintain_aspect_ratio:
            return width, height

        side = min(width, height)
        cr.translate((width - side) / 2, (height - side) / 2)

        return side, side

    # Catmull-Rom-to-Bezier: a smooth curve through every given point
    # (not just near them, unlike a plain Bezier fit) - requested for
    # X-Y Scope specifically ("more curved lines like a real x-y
    # scope"), since a real analog scope's electron beam physically
    # traces a continuous curve rather than the straight polyline
    # segments a plain move_to/line_to chain draws between discrete
    # samples. Standard technique: the Bezier control points for the
    # segment between p1 and p2 are derived from the *surrounding*
    # points p0 and p3, so each segment's tangent naturally continues
    # the curve's direction through its neighbors instead of putting a
    # visible kink at every sample.
    def catmull_rom_control_points(self, p0, p1, p2, p3):

        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)

        return c1, c2

    # One continuous smooth path through every point, single color -
    # the caller sets the source and calls stroke() once afterward.
    def stroke_smooth_path(self, cr, points):

        n = len(points)

        if n < 2:
            return

        cr.move_to(*points[0])

        if n == 2:
            cr.line_to(*points[1])
            return

        for i in range(n - 1):

            p0 = points[i - 1] if i > 0 else points[i]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[i + 2] if i + 2 < n else points[i + 1]

            c1, c2 = self.catmull_rom_control_points(p0, p1, p2, p3)
            cr.curve_to(c1[0], c1[1], c2[0], c2[1], p2[0], p2[1])

    # Same smooth curve with a color that changes along the trace's
    # length - for the "rainbow comet trail" color mode. Same-color
    # runs (the per-point level quantized to RAINBOW_RUN_STEPS
    # buckets) are stroked as one path instead of one stroke() per
    # segment: the curve geometry is built from exactly the same
    # control points as the per-segment version, so the trace shape is
    # identical - only the color switches at run boundaries.
    def stroke_smooth_path_rainbow(self, cr, points, opacity):

        n = len(points)

        if n < 2:
            return

        run_key = rainbow_run_key(0.0)
        cr.set_source_rgba(*self.mode_color(rainbow_run_level(run_key)), opacity)
        cr.move_to(*points[0])

        # Inlined rainbow_run_key arithmetic (i / (n-2) is 0..1 by
        # construction here, so no clamp is needed): a Python function
        # call per point was the loop's own biggest cost once the
        # stroke-per-point overhead was gone.
        denom = max(1, n - 2)

        for i in range(n - 1):

            p0 = points[i - 1] if i > 0 else points[i]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[i + 2] if i + 2 < n else points[i + 1]

            key = i * RAINBOW_RUN_STEPS // denom

            if key != run_key:
                cr.stroke()
                cr.set_source_rgba(*self.mode_color(rainbow_run_level(key)), opacity)
                cr.move_to(*p1)
                run_key = key

            if n == 2:
                cr.line_to(*p2)
            else:
                c1, c2 = self.catmull_rom_control_points(p0, p1, p2, p3)
                cr.curve_to(c1[0], c1[1], c2[0], c2[1], p2[0], p2[1])

        cr.stroke()

    # The original plain polyline, kept as an option (Curved Lines
    # toggle) rather than replacing it outright.
    def stroke_straight_path(self, cr, points):

        if len(points) < 2:
            return

        cr.move_to(*points[0])

        for p in points[1:]:
            cr.line_to(*p)

    def stroke_straight_path_rainbow(self, cr, points, opacity):

        n = len(points)

        if n < 2:
            return

        # Same run-merging as stroke_smooth_path_rainbow: consecutive
        # points whose quantized level lands in the same bucket share
        # one stroke; each run starts at the previous run's last point
        # so the polyline stays gapless.
        run_key = rainbow_run_key(0.0)
        cr.set_source_rgba(*self.mode_color(rainbow_run_level(run_key)), opacity)
        cr.move_to(*points[0])

        # Inlined rainbow_run_key arithmetic (see
        # stroke_smooth_path_rainbow): a Python function call per
        # point was the loop's own biggest cost once the
        # stroke-per-point overhead was gone.
        denom = max(1, n - 1)

        for i in range(1, n):

            key = i * RAINBOW_RUN_STEPS // denom

            if key != run_key:
                cr.stroke()
                cr.set_source_rgba(*self.mode_color(rainbow_run_level(key)), opacity)
                cr.move_to(*points[i - 1])
                run_key = key

            cr.line_to(*points[i])

        cr.stroke()
