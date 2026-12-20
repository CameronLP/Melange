# kinds/vectorscope.py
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


"""Vector Scope."""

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


class VectorScopeMixin:
    """Vector Scope. Mixed into AuxVisualizerWindow."""

    def on_vector_persistence_changed(self, scale):

        self.vector_persistence = scale.get_value()

    def on_vector_dot_size_changed(self, scale):

        self.vector_dot_size = scale.get_value()

    def stereo_correlation(self):

        # Pearson correlation of L and R over the current chunk: +1.0
        # is mono (identical channels), 0.0 is wide/uncorrelated
        # stereo, -1.0 is fully out of phase (a real mono-compatibility
        # problem if sustained - summing to mono would cancel toward
        # silence) - the standard reading a hardware/software
        # correlation meter shows next to a goniometer.
        count = min(len(self.left), len(self.right))

        if count == 0:
            return 0.0

        left, right = self.left[:count], self.right[:count]
        # math.sumprod loops in C: ~5x faster than the generator sums.
        sum_lr = math.sumprod(left, right)
        sum_ll = math.sumprod(left, left)
        sum_rr = math.sumprod(right, right)

        denominator = math.sqrt(sum_ll * sum_rr)

        if denominator < 1e-9:
            return 0.0

        return max(-1.0, min(1.0, sum_lr / denominator))

    def vector_auto_gain_step(self, left, right):
        """Auto Gain for this frame's samples: follows the loudest
        recent point (fast up, slow down) and returns the scale factor
        that puts it ~80% of the way to the edge, at most 8x."""

        # The loudest point's distance along the M or S axis:
        # max(|l + r|, |l - r|) / sqrt(2), and max(|l + r|, |l - r|) is
        # exactly |l| + |r|, which map() can find without a Python loop.
        peak = max(map(operator.add, map(abs, left), map(abs, right))) * 0.70710678
        if peak > self.vector_envelope:
            self.vector_envelope = peak
        else:
            self.vector_envelope = self.vector_envelope * 0.97 + peak * 0.03

        return min(8.0, 0.8 * math.sqrt(2) / max(self.vector_envelope, 0.8 * math.sqrt(2) / 8.0))

    def draw_vector_scope(self, cr, width, height):

        width, height = self.apply_aspect_letterbox(cr, width, height)

        bg = self.canvas_background_rgb()

        if (
            self.vector_surface is None
            or self.vector_surface.get_width() != width
            or self.vector_surface.get_height() != height
        ):
            if self.vector_surface is not None:
                self.vector_surface.finish()
            self.vector_surface = cairo.ImageSurface(
                cairo.FORMAT_ARGB32, max(1, width), max(1, height)
            )
            fresh = cairo.Context(self.vector_surface)
            if self.background_is_opaque():
                fresh.set_source_rgb(*bg)
                fresh.paint()

        trail_cr = cairo.Context(self.vector_surface)

        # Phosphor-persistence trick: instead of clearing to the
        # background every frame (which would make this just a
        # differently-rotated X-Y Scope), partially overpaint the
        # existing trail with the background color at a low alpha -
        # old points fade out exponentially over several frames rather
        # than vanishing instantly, which is what makes a goniometer's
        # display read as a "cloud" with density/shape instead of a
        # single instantaneous dot.
        if not self.background_is_opaque():
            # Fade the trail's alpha instead of painting a color over it.
            trail_cr.set_operator(cairo.OPERATOR_DEST_OUT)
            trail_cr.set_source_rgba(0, 0, 0, 1.0 - self.vector_persistence)
        else:
            trail_cr.set_operator(cairo.OPERATOR_OVER)
            trail_cr.set_source_rgba(*bg, 1.0 - self.vector_persistence)
        trail_cr.rectangle(0, 0, width, height)
        trail_cr.fill()

        # The fade above may have used DEST_OUT (see-through background);
        # the new dots must be painted normally, or they erase themselves.
        trail_cr.set_operator(cairo.OPERATOR_OVER)

        cx, cy = width / 2, height / 2
        radius = min(width, height) / 2 - 12
        count = min(len(self.left), len(self.right))

        # Mid/side below are (L±R)/sqrt(2), so a full-scale signal
        # reaches sqrt(2) - divide that out so the full-scale diamond
        # (|L|, |R| <= 1) just touches the edges. It used to be plotted
        # sqrt(2) too big, so loud passages ran into the boundary.
        base = radius / math.sqrt(2)
        scale_x = base * self.scope_scale_x
        scale_y = base * self.scope_scale_y

        if self.vector_auto_gain and count:
            peak = max(
                max(abs(l + r), abs(l - r)) * 0.70710678
                for l, r in zip(self.left, self.right)
            )
            if peak > self.vector_envelope:
                self.vector_envelope = peak
            else:
                self.vector_envelope = self.vector_envelope * 0.97 + peak * 0.03

            # Loudest recent point at ~80% of the way to the edge; at
            # most 8x for near-silence.
            gain = min(8.0, 0.8 * math.sqrt(2) / max(self.vector_envelope, 0.8 * math.sqrt(2) / 8.0))
            scale_x *= gain
            scale_y *= gain

        # Rotated 45° from a plain L/R plot - Mid ((L+R)/sqrt(2)) on
        # the vertical axis, Side ((L-R)/sqrt(2)) on the horizontal -
        # the standard goniometer convention: mono material (L == R)
        # draws a vertical line since Side is always 0, and fully out-
        # of-phase material (L == -R) draws a horizontal line since Mid
        # is always 0. A plain, unrotated L-vs-R plot (the existing X-Y
        # Scope) doesn't carry this same "read stereo width/phase at a
        # glance" meaning.
        half_dot = self.vector_dot_size / 2
        rainbow = self.color_mode not in ("solid", "classic")
        run_key = None    # current rainbow run bucket (see the loop below)
        denom = max(1, count - 1)    # for the inlined run-key arithmetic

        if not rainbow:
            trail_cr.set_source_rgba(
                self.color.red, self.color.green, self.color.blue, 0.85
            )

        for i in range(count):

            mid = (self.left[i] + self.right[i]) * 0.70710678
            side = (self.left[i] - self.right[i]) * 0.70710678

            px = cx + side * scale_x
            py = cy - mid * scale_y

            if rainbow:
                # Colored by sample index within the current chunk,
                # not position in the M/S plane - a moving rainbow
                # cycling through the cloud over time, rather than a
                # fixed color-by-location scheme that would fight the
                # persistence trail's own sense of "recent." The index
                # only ever rises, so consecutive dots almost always
                # quantize into the same RAINBOW_RUN_STEPS bucket and
                # fill as one run (one fill() per run of dots instead
                # of one per dot - the index-ordered sweep makes this
                # the ideal run-merging case). Key arithmetic inlined,
                # as in the other rainbow loops.
                key = i * RAINBOW_RUN_STEPS // denom

                if key != run_key:
                    if run_key is not None:
                        trail_cr.fill()
                    trail_cr.set_source_rgba(
                        *self.mode_color(rainbow_run_level(key)), 0.85
                    )
                    run_key = key

                trail_cr.rectangle(
                    px - half_dot, py - half_dot,
                    self.vector_dot_size, self.vector_dot_size
                )
            else:
                trail_cr.rectangle(
                    px - half_dot, py - half_dot,
                    self.vector_dot_size, self.vector_dot_size
                )

        # Fill whatever the loop left on the path: the last rainbow run's
        # dots, or the whole single-color cloud.
        trail_cr.fill()

        cr.set_source_surface(self.vector_surface, 0, 0)
        cr.paint()

        # Axis lines and labels are drawn fresh onto the visible
        # context every frame, not into vector_surface - they're fixed
        # reference marks, not part of the fading signal trail.
        cr.set_source_rgba(*self.canvas_foreground_rgba(0.18))
        cr.set_line_width(1.0)
        cr.move_to(cx, 0)
        cr.line_to(cx, height)
        cr.stroke()
        cr.move_to(0, cy)
        cr.line_to(width, cy)
        cr.stroke()

        # Full-scale reference: where |L| or |R| reaches 1 (without
        # Auto Gain the cloud can't go past it).
        if not self.vector_auto_gain:
            base_edge = radius / math.sqrt(2)
            edge_x = base_edge * self.scope_scale_x
            edge_y = base_edge * self.scope_scale_y
            cr.set_source_rgba(*self.canvas_foreground_rgba(0.12))
            cr.move_to(cx, cy - edge_y)
            cr.line_to(cx + edge_x, cy)
            cr.line_to(cx, cy + edge_y)
            cr.line_to(cx - edge_x, cy)
            cr.close_path()
            cr.stroke()

        if self.show_labels:

            self.draw_text_label(cr, cx - 4, 14, "M")
            self.draw_text_label(cr, width - 16, cy + 4, "S")

            correlation = self.stereo_correlation()

            self.draw_text_label(
                cr, cx - 24, height - 6, f"Corr {correlation:+.2f}"
            )
