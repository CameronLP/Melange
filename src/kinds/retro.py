# kinds/retro.py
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


"""Retro Meters: three analogue needle meters - bass, mid and treble -
with a red zone and a peak lamp. Each needle is a damped spring (VU
ballistics: about 0.3 s to swing up), stepped in small slices so it
moves the same at any frame rate. Animated (ANIMATED_AUX_KINDS), so the
needles swing smoothly between audio chunks."""

import math
import time

import cairo

from melange.aux_common import band_level

RETRO_FACE_CHOICES = [("cream", "Cream"), ("black", "Black")]
RETRO_BALLISTICS = {"vu": (2.2, 0.82), "fast": (6.0, 0.7)}   # Hz, damping
RETRO_LABELS = ("BASS", "MID", "TREBLE")
# Where the red zone starts on the scale, and the scale marks (position, text).
RETRO_RED = 0.72
RETRO_MARKS = ((0.0, "-20"), (0.23, "-10"), (0.4, "-7"), (0.5, "-5"), (0.6, "-3"), (RETRO_RED, "0"), (1.0, "+3"))


class RetroMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_retro_state(self):

        self.retro_face = "cream"
        self.retro_ballistics = "vu"
        self.retro_peak_lamp = True
        self.retro_split_low = 250.0
        self.retro_split_high = 4000.0
        self.retro_needles = [0.0, 0.0, 0.0]
        self.retro_velocity = [0.0, 0.0, 0.0]
        self.retro_lamps = [0.0, 0.0, 0.0]     # time each lamp lit
        self.retro_last_time = 0.0

        if self.kind == "retro":
            self.color_style = "classic"
            self.show_labels = True

    def retro_reset(self):

        self.retro_needles = [0.0, 0.0, 0.0]
        self.retro_velocity = [0.0, 0.0, 0.0]

    def retro_active(self):

        return self.audio_is_fresh() or any(n > 0.002 for n in self.retro_needles) or any(
            abs(v) > 0.01 for v in self.retro_velocity
        )

    def retro_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.retro_last_time, now)
        self.retro_last_time = now

        magnitudes = self.fresh_magnitudes()
        low = max(40.0, min(self.retro_split_low, self.retro_split_high / 2))
        bands = ((20.0, low), (low, self.retro_split_high), (self.retro_split_high, 20000.0))
        hz, damping_ratio = RETRO_BALLISTICS.get(self.retro_ballistics, RETRO_BALLISTICS["vu"])
        stiffness = (2 * math.pi * hz) ** 2
        damping = 2 * damping_ratio * math.sqrt(stiffness)
        steps = max(1, int(dt / 0.004))
        for i, band in enumerate(bands):
            # Needle position: the band level with headroom - the red
            # zone (RETRO_RED) is about where a loud band sits.
            target = min(1.08, (band_level(magnitudes, *band) if magnitudes else 0.0) / 0.95)
            needle, velocity = self.retro_needles[i], self.retro_velocity[i]
            for _ in range(steps):
                velocity += (stiffness * (target - needle) - damping * velocity) * dt / steps
                needle += velocity * dt / steps
            # The pin stops it at both ends.
            if needle < 0:
                needle, velocity = 0.0, max(0.0, velocity)
            elif needle > 1.05:
                needle, velocity = 1.05, min(0.0, velocity)
            self.retro_needles[i], self.retro_velocity[i] = needle, velocity
            if needle >= 0.98:
                self.retro_lamps[i] = now

    def draw_retro(self, cr, width, height):

        self.paint_background(cr)
        self.retro_step()

        gap = 8
        if width >= height * 1.4:
            cell_w, cell_h = (width - gap * 4) / 3, height - gap * 2
            cells = [(gap + i * (cell_w + gap), gap) for i in range(3)]
        else:
            cell_w, cell_h = width - gap * 2, (height - gap * 4) / 3
            cells = [(gap, gap + i * (cell_h + gap)) for i in range(3)]

        now = time.monotonic()
        for i, (x, y) in enumerate(cells):
            self.draw_retro_meter(cr, x, y, cell_w, cell_h, i, now)

    def draw_retro_meter(self, cr, x, y, w, h, index, now):

        cream = self.retro_face == "cream"
        face = (0.93, 0.89, 0.76) if cream else (0.1, 0.1, 0.11)
        ink = (0.15, 0.13, 0.1) if cream else (0.85, 0.85, 0.82)
        red = (0.78, 0.12, 0.1)

        self.rounded_rect_path(cr, x, y, w, h, min(8.0, w / 10))
        lit = cairo.LinearGradient(0, y, 0, y + h)
        lit.add_color_stop_rgb(0, *(min(1.0, c + 0.05) for c in face))
        lit.add_color_stop_rgb(1, *(c * 0.9 for c in face))
        cr.set_source(lit)
        cr.fill()

        # The scale: an arc above a pivot below the face's bottom edge.
        cx = x + w / 2
        radius = min(w * 0.62, h * 1.05)
        cy = y + h + radius * 0.25
        sweep = math.radians(48)
        start = -math.pi / 2 - sweep

        def angle(position):
            return start + 2 * sweep * position

        arc_r = radius * 0.86
        cr.set_line_width(max(1.0, radius * 0.012))
        cr.set_source_rgb(*ink)
        cr.arc(cx, cy, arc_r, angle(0), angle(RETRO_RED))
        cr.stroke()
        cr.set_line_width(max(2.0, radius * 0.035))
        cr.set_source_rgb(*red)
        cr.arc(cx, cy, arc_r + radius * 0.015, angle(RETRO_RED), angle(1.0))
        cr.stroke()

        cr.set_line_width(max(1.0, radius * 0.01))
        for position, text in RETRO_MARKS:
            a = angle(position)
            cr.set_source_rgb(*(red if position >= RETRO_RED else ink))
            cr.move_to(cx + arc_r * math.cos(a), cy + arc_r * math.sin(a))
            cr.line_to(cx + (arc_r + radius * 0.07) * math.cos(a), cy + (arc_r + radius * 0.07) * math.sin(a))
            cr.stroke()
            if self.show_labels and w > 110:
                cr.select_font_face("sans-serif", 0, 0)
                cr.set_font_size(max(7.0, min(11.0, radius * 0.07)))
                extents = cr.text_extents(text)
                tx = cx + (arc_r + radius * 0.15) * math.cos(a) - extents.width / 2
                ty = cy + (arc_r + radius * 0.15) * math.sin(a) + extents.height / 2
                cr.move_to(tx, ty)
                cr.show_text(text)

        if self.show_labels:
            cr.select_font_face("sans-serif", 0, 1)
            cr.set_font_size(max(7.0, min(13.0, h * 0.11)))
            text = RETRO_LABELS[index]
            extents = cr.text_extents(text)
            cr.set_source_rgb(*ink)
            cr.move_to(cx - extents.width / 2, y + h - max(6.0, h * 0.12))
            cr.show_text(text)

        # Needle, clipped to the face.
        needle = self.retro_needles[index]
        a = angle(min(1.04, needle))
        if self.color_mode == "classic":
            needle_rgb = (0.1, 0.08, 0.06) if cream else (0.95, 0.4, 0.2)
        else:
            needle_rgb = self.kind_color(needle, index / 2)
        cr.save()
        self.rounded_rect_path(cr, x, y, w, h, min(8.0, w / 10))
        cr.clip()
        cr.set_source_rgb(*needle_rgb)
        cr.set_line_width(max(1.2, radius * 0.014))
        cr.move_to(cx + radius * 0.2 * math.cos(a), cy + radius * 0.2 * math.sin(a))
        cr.line_to(cx + radius * 0.97 * math.cos(a), cy + radius * 0.97 * math.sin(a))
        cr.stroke()
        cr.restore()

        # Peak lamp: lights in the red zone, holds half a second.
        if self.retro_peak_lamp:
            on = now - self.retro_lamps[index] < 0.5
            lamp_r = max(2.5, min(6.0, w * 0.03))
            lx, ly = x + w - lamp_r * 2.5, y + lamp_r * 2.5
            if on:
                glow = cairo.RadialGradient(lx, ly, 0, lx, ly, lamp_r * 3)
                glow.add_color_stop_rgba(0, 1.0, 0.25, 0.15, 0.6)
                glow.add_color_stop_rgba(1, 1.0, 0.25, 0.15, 0.0)
                cr.set_source(glow)
                cr.arc(lx, ly, lamp_r * 3, 0, 2 * math.pi)
                cr.fill()
            cr.set_source_rgb(*((1.0, 0.3, 0.2) if on else (0.35, 0.1, 0.08)))
            cr.arc(lx, ly, lamp_r, 0, 2 * math.pi)
            cr.fill()
