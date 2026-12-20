# kinds/radial.py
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


"""Radial Spectrum: the Spectrum's bars bent into a ring around a
centre that glows with the bass. Same band levels, decay and peak hold
as the Spectrum (update_spectrum_levels), so it reacts exactly as
reliably - every frame is the spectrum itself, nothing is detected."""

import math
import time

import cairo

from melange.aux_common import band_level

RADIAL_STYLE_CHOICES = [("bars", "Bars"), ("line", "Line"), ("dots", "Dots")]
RADIAL_GRADIENT_CHOICES = [("around", "Around the Ring"), ("outward", "Outward")]


class RadialMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_radial_state(self):

        self.radial_style = "bars"
        self.radial_inner = 0.35          # inner radius, share of the outer
        self.radial_height_scale = 1.0
        self.radial_mirror = True         # bars mirrored left/right
        self.radial_spin = 0.0            # degrees per second
        self.radial_bass_glow = True
        self.radial_gradient_direction = "around"
        self.radial_angle = 0.0
        self.radial_last_time = 0.0
        self.radial_bass = 0.0

        if self.kind == "radial":
            self.num_bars = 48
            self.color_style = "gradient"

    def radial_reset(self):

        self.radial_bass = 0.0
        self.radial_angle = 0.0
        self.bar_levels = []

    def draw_radial(self, cr, width, height):

        self.paint_background(cr)
        self.update_spectrum_levels()

        now = time.monotonic()
        dt = self.frame_dt(self.radial_last_time, now, 0.25)
        self.radial_last_time = now
        self.radial_angle = (self.radial_angle + math.radians(self.radial_spin) * dt) % (2 * math.pi)

        if len(self.spectrum_buffer) == self.spectrum_buffer.maxlen:
            bass = band_level(self.current_magnitudes(), 30, 150)
        else:
            bass = 0.0
        self.radial_bass = max(bass, self.radial_bass * self.decay)

        levels = list(self.bar_levels)
        holds = list(self.spectrum_bar_holds) if self.peak_hold else []
        count = len(levels)
        if not count:
            return

        cx, cy = width / 2, height / 2
        label_room = 14 if self.show_labels else 0
        outer = max(8.0, min(width, height) / 2 - 6 - label_room)
        inner = outer * self.radial_inner
        reach = (outer - inner) * self.radial_height_scale

        # Mirrored: low frequencies at the top, running down both sides
        # to the treble at the bottom - symmetric, like most radial
        # spectrum designs. Otherwise once round clockwise.
        if self.radial_mirror:
            slots = [(i, -math.pi / 2 + math.pi * (i + 0.5) / count) for i in range(count)]
            slots += [(i, -math.pi / 2 - math.pi * (i + 0.5) / count) for i in range(count)]
            span = math.pi / count
        else:
            slots = [(i, -math.pi / 2 + 2 * math.pi * (i + 0.5) / count) for i in range(count)]
            span = 2 * math.pi / count

        if self.radial_bass_glow:
            r, g, b = self.kind_color(self.radial_bass, 0.0)
            glow = cairo.RadialGradient(cx, cy, 0, cx, cy, inner)
            glow.add_color_stop_rgba(0.0, r, g, b, 0.15 + 0.7 * self.radial_bass)
            glow.add_color_stop_rgba(1.0, r, g, b, 0.0)
            cr.set_source(glow)
            cr.arc(cx, cy, inner * (0.85 + 0.25 * self.radial_bass), 0, 2 * math.pi)
            cr.fill()

        cr.set_source_rgba(1, 1, 1, 0.12)
        cr.set_line_width(1)
        cr.arc(cx, cy, inner, 0, 2 * math.pi)
        cr.stroke()

        def color_at(i, level, t_out):
            if self.radial_gradient_direction == "outward":
                return self.kind_color(level, t_out)
            return self.kind_color(level, i / max(1, count - 1))

        angle0 = self.radial_angle

        if self.radial_style == "line":
            points = []
            for i, angle in sorted(slots, key=lambda s: s[1]):
                radius = inner + reach * min(1.0, levels[i])
                points.append((cx + radius * math.cos(angle + angle0), cy + radius * math.sin(angle + angle0), i))
            cr.set_line_width(2)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            for (x0, y0, i), (x1, y1, _) in zip(points, points[1:] + points[:1]):
                cr.set_source_rgb(*color_at(i, levels[i], levels[i]))
                cr.move_to(x0, y0)
                cr.line_to(x1, y1)
                cr.stroke()
        else:
            width_angle = span * 0.7
            for i, angle in slots:
                level = min(1.0, levels[i])
                a = angle + angle0
                length = reach * level
                if self.radial_style == "dots":
                    radius = inner + length
                    size = max(1.5, min(6.0, outer * span * 0.35)) * (0.5 + level)
                    cr.set_source_rgb(*color_at(i, level, level))
                    cr.arc(cx + radius * math.cos(a), cy + radius * math.sin(a), size, 0, 2 * math.pi)
                    cr.fill()
                    continue
                if length < 0.5:
                    continue
                if self.radial_gradient_direction == "outward" and self.color_mode not in ("solid", "classic"):
                    gradient = cairo.RadialGradient(cx, cy, inner, cx, cy, inner + reach)
                    for step in range(5):
                        gradient.add_color_stop_rgb(step / 4, *self.kind_color(level, step / 4))
                    cr.set_source(gradient)
                else:
                    cr.set_source_rgb(*color_at(i, level, level))
                cr.arc(cx, cy, inner + length, a - width_angle / 2, a + width_angle / 2)
                cr.arc_negative(cx, cy, inner, a + width_angle / 2, a - width_angle / 2)
                cr.close_path()
                cr.fill()

        if holds:
            cr.set_line_width(2)
            for i, angle in slots:
                if i >= len(holds) or holds[i] <= levels[i] + 0.01:
                    continue
                radius = inner + reach * min(1.0, holds[i])
                a = angle + angle0
                cr.set_source_rgba(*self.peak_hold_draw_color(base=self.kind_color(holds[i], i / max(1, count - 1))))
                cr.arc(cx, cy, radius, a - span * 0.35, a + span * 0.35)
                cr.stroke()

        if self.show_labels:
            low = f"{self.freq_min:.0f} Hz"
            high = f"{self.freq_max / 1000:.0f} kHz" if self.freq_max >= 1000 else f"{self.freq_max:.0f} Hz"
            self.draw_text_label(cr, cx - self.label_width(cr, low) / 2, cy - outer - 2, low)
            if self.radial_mirror:
                self.draw_text_label(cr, cx - self.label_width(cr, high) / 2, cy + outer + 12, high)
