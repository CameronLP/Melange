# kinds/trails.py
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


"""Lissajous Trails: the X-Y trace (left against right) on a phosphor
layer that fades slowly, with a glow - an analogue oscilloscope's look.
The layer is an alpha surface faded with DEST_OUT each frame, so any
background (transparent included) shows through it."""

import math
import time

import cairo

# At most this many points per frame (a chunk can be ~2000 samples).
TRAILS_MAX_POINTS = 700
# Segments per colour step in Gradient style.
TRAILS_COLOR_RUN = 24


class TrailsMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_trails_state(self):

        self.trails_persistence = 0.85    # kept per 1/30 s
        self.trails_line_width = 1.5
        self.trails_glow = True
        self.trails_goniometer = False
        self.trails_zoom = 1.0
        self.trails_surface = None
        self.trails_last_time = 0.0

        if self.kind == "trails":
            self.color_style = "solid"

    def trails_reset(self):

        self.trails_surface = None

    def draw_trails(self, cr, width, height):

        self.paint_background(cr)

        w, h = max(1, int(width)), max(1, int(height))
        surface = self.trails_surface
        if surface is None or surface.get_width() != w or surface.get_height() != h:
            surface = self.trails_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)

        now = time.monotonic()
        dt = self.frame_dt(self.trails_last_time, now, 0.5)
        self.trails_last_time = now

        layer = cairo.Context(surface)
        # Fade what's there: keep `persistence` of it per 1/30 s.
        keep = self.trails_persistence ** (dt * 30)
        layer.set_operator(cairo.OPERATOR_DEST_OUT)
        layer.set_source_rgba(0, 0, 0, 1.0 - keep)
        layer.paint()
        layer.set_operator(cairo.OPERATOR_OVER)

        left, right = self.left, self.right
        count = min(len(left), len(right))
        if count > 1:
            stride = max(1, count // TRAILS_MAX_POINTS)
            cx, cy = w / 2, h / 2
            scale = min(w, h) / 2 * 0.9 * self.trails_zoom
            points = []
            for i in range(0, count, stride):
                x, y = left[i], right[i]
                if self.trails_goniometer:
                    # Mid up, side across (rotated 45 degrees).
                    x, y = (x - y) * 0.7071, (x + y) * 0.7071
                points.append((cx + x * scale, cy - y * scale))

            level = min(1.0, math.sqrt(sum(p * p for p in left[::stride]) / max(1, len(left[::stride]))) * 2.5)
            layer.set_line_join(cairo.LINE_JOIN_ROUND)
            layer.set_line_cap(cairo.LINE_CAP_ROUND)

            passes = [(self.trails_line_width * 4, 0.12), (self.trails_line_width, 0.9)] if self.trails_glow else [(self.trails_line_width, 0.9)]
            gradient = self.color_mode not in ("solid", "classic")
            for line_width, alpha in passes:
                layer.set_line_width(line_width)
                if not gradient:
                    layer.set_source_rgba(*self.kind_color(level, 0.0), alpha)
                    layer.move_to(*points[0])
                    for p in points[1:]:
                        layer.line_to(*p)
                    layer.stroke()
                    continue
                # Gradient: the palette runs along the trace, oldest
                # sample first.
                for start in range(0, len(points) - 1, TRAILS_COLOR_RUN):
                    run = points[start:start + TRAILS_COLOR_RUN + 1]
                    layer.set_source_rgba(*self.kind_color(level, start / len(points)), alpha)
                    layer.move_to(*run[0])
                    for p in run[1:]:
                        layer.line_to(*p)
                    layer.stroke()

        cr.set_source_surface(surface, 0, 0)
        cr.paint()

        if self.show_labels:
            if self.trails_goniometer:
                self.draw_text_label(cr, w / 2 - 10, 14, "Mid")
                self.draw_text_label(cr, w - 34, h / 2 + 4, "Side")
            else:
                self.draw_text_label(cr, w - 16, h / 2 + 4, "L")
                self.draw_text_label(cr, w / 2 - 4, 14, "R")
