# kinds/polar.py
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


"""Polar Waveform: the waveform wrapped around a circle, so it wobbles
like a living ring; the ring itself swells with the loudness. Line,
filled, or two rings (left inside, right outside). The end of the span
is cross-faded into its start so the loop has no seam."""

import math
from collections import deque

import cairo

POLAR_STYLE_CHOICES = [("line", "Line"), ("filled", "Filled"), ("stereo", "Left and Right")]
POLAR_POINTS = 360
POLAR_BUFFER = 4096


class PolarMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_polar_state(self):

        self.polar_style = "line"
        self.polar_span = 1024            # samples around the ring
        self.polar_scale = 1.0
        self.polar_pulse = True
        self.polar_line_width = 2.0
        self.polar_glow = True
        self.polar_left = deque(maxlen=POLAR_BUFFER)
        self.polar_right = deque(maxlen=POLAR_BUFFER)
        self.polar_level = 0.0

        if self.kind == "polar":
            self.color_style = "gradient"

    def polar_hear(self, left, right, mono):

        self.polar_left.extend(left)
        self.polar_right.extend(right)

    def polar_reset(self):

        self.polar_left.clear()
        self.polar_right.clear()
        self.polar_level = 0.0

    def polar_ring(self, samples):
        """POLAR_POINTS values around the ring from the newest `span`
        samples, the last eighth faded into the first."""

        span = min(len(samples), int(self.polar_span))
        if span < 16:
            return [0.0] * POLAR_POINTS
        recent = list(samples)[-span:]
        blend = span // 8
        body = recent[:span - blend]
        tail = recent[span - blend:]
        for i, value in enumerate(tail):
            t = (i + 1) / (blend + 1)
            body[i] = body[i] * t + value * (1 - t)
        step = len(body) / POLAR_POINTS
        return [body[min(len(body) - 1, int(i * step))] for i in range(POLAR_POINTS)]

    def draw_polar(self, cr, width, height):

        self.paint_background(cr)

        left, right = self.polar_left, self.polar_right
        count = len(left)
        if count:
            recent = list(left)[-512:]
            level = min(1.0, math.sqrt(sum(v * v for v in recent) / len(recent)) * 3.0)
        else:
            level = 0.0
        self.polar_level = max(level, self.polar_level * self.decay)

        cx, cy = width / 2, height / 2
        outer = max(10.0, min(width, height) / 2 - 6)
        base = outer * (0.42 + (0.18 * self.polar_level if self.polar_pulse else 0.0))
        amplitude = outer * 0.38 * self.polar_scale

        if self.polar_style == "stereo":
            rings = [(self.polar_ring(left), base * 0.78, 0.0), (self.polar_ring(right), base * 1.08, 1.0)]
        else:
            mono = [(l + r) / 2 for l, r in zip(left, right)]
            rings = [(self.polar_ring(mono), base, None)]

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        for values, radius0, tint in rings:
            points = []
            for i, v in enumerate(values):
                a = -math.pi / 2 + 2 * math.pi * i / POLAR_POINTS
                radius = max(2.0, radius0 + v * amplitude)
                points.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))

            gradient = self.color_mode not in ("solid", "classic")

            def trace():
                cr.move_to(*points[0])
                for p in points[1:]:
                    cr.line_to(*p)
                cr.close_path()

            if self.polar_style == "filled":
                if gradient:
                    fill = cairo.RadialGradient(cx, cy, 0, cx, cy, radius0 + amplitude)
                    for k in range(5):
                        fill.add_color_stop_rgba(k / 4, *self.kind_color(self.polar_level, k / 4), 0.85)
                    cr.set_source(fill)
                else:
                    cr.set_source_rgba(*self.kind_color(self.polar_level, 0.5), 0.75)
                trace()
                cr.fill()

            passes = [(self.polar_line_width * 4, 0.15), (self.polar_line_width, 1.0)] if self.polar_glow else [(self.polar_line_width, 1.0)]
            for line_width, alpha in passes:
                cr.set_line_width(line_width)
                if gradient and tint is None:
                    # The palette runs around the ring.
                    for k in range(0, POLAR_POINTS, 12):
                        cr.set_source_rgba(*self.kind_color(self.polar_level, k / POLAR_POINTS), alpha)
                        cr.move_to(*points[k])
                        for p in points[k + 1:k + 13] + ([points[0]] if k + 12 >= POLAR_POINTS else []):
                            cr.line_to(*p)
                        cr.stroke()
                else:
                    position = tint if tint is not None else 0.5
                    cr.set_source_rgba(*self.kind_color(self.polar_level, position), alpha)
                    trace()
                    cr.stroke()

        if self.show_labels and self.polar_style == "stereo":
            self.draw_text_label(cr, cx - 3, cy + 4, "L")
            self.draw_text_label(cr, cx + base * 1.08 + amplitude * 0.3, cy + 4, "R")
