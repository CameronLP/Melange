# kinds/starfield.py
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


"""Starfield: flying through stars, faster the louder it is. The bass
stretches them into streaks, the treble makes them twinkle. Animated
(ANIMATED_AUX_KINDS); the levels are read every frame, nothing waits
for a detected beat."""

import math
import random
import time

from melange.aux_common import band_level

STARFIELD_BASS = (30.0, 150.0)
STARFIELD_MIDS = (150.0, 4000.0)
STARFIELD_TREBLE = (4000.0, 14000.0)
STARFIELD_FAR = 8.0
STARFIELD_NEAR = 0.15


class StarfieldMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_starfield_state(self):

        self.starfield_count = 400
        self.starfield_speed = 1.0
        self.starfield_streaks = True
        self.starfield_twinkle = True
        self.starfield_stars = []         # [x, y, z, twinkle phase]
        self.starfield_levels = [0.0, 0.0, 0.0]
        self.starfield_last_time = 0.0
        self.starfield_cruise = 0.0       # eased overall speed

        if self.kind == "starfield":
            self.color_style = "solid"
            self.color.parse("#dfe8ff")
            self.decay = 0.85

    def starfield_reset(self):

        self.starfield_stars = []
        self.starfield_levels = [0.0, 0.0, 0.0]
        self.starfield_cruise = 0.0

    def starfield_active(self):

        return self.audio_is_fresh() or self.starfield_cruise > 0.01

    @staticmethod
    def new_star(z=None):

        return [random.uniform(-1, 1), random.uniform(-1, 1),
                z if z is not None else random.uniform(STARFIELD_NEAR, STARFIELD_FAR),
                random.uniform(0, 2 * math.pi)]

    def starfield_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.starfield_last_time, now)
        self.starfield_last_time = now

        magnitudes = self.fresh_magnitudes()
        fall = self.decay ** (dt * 30)
        for i, band in enumerate((STARFIELD_BASS, STARFIELD_MIDS, STARFIELD_TREBLE)):
            level = band_level(magnitudes, *band) if magnitudes else 0.0
            self.starfield_levels[i] = max(level, self.starfield_levels[i] * fall)
        bass, mids, treble = self.starfield_levels

        count = int(self.starfield_count)
        stars = self.starfield_stars
        while len(stars) < count:
            stars.append(self.new_star())
        del stars[count:]

        # Speed: a slow drift when quiet, rushing when loud; eased so
        # it surges rather than jumps.
        loud = max(bass, mids)
        target = (0.15 + 2.6 * loud + 1.6 * bass) * self.starfield_speed if magnitudes else 0.0
        self.starfield_cruise += (target - self.starfield_cruise) * min(1.0, dt * 6)
        travel = self.starfield_cruise * dt * 2.0
        for star in stars:
            star[2] -= travel
            star[3] += dt * (3 + 9 * treble)
            if star[2] < STARFIELD_NEAR:
                star[:] = self.new_star(STARFIELD_FAR)
        return travel

    def draw_starfield(self, cr, width, height):

        self.paint_background(cr)
        travel = self.starfield_step()
        bass, _, treble = self.starfield_levels

        cx, cy = width / 2, height / 2
        scale = max(width, height) / 2
        streak = (0.3 + 3.0 * bass) if self.starfield_streaks else 0.0
        size = max(0.6, min(width, height) / 300)
        cr.set_line_cap(1)  # round
        for x, y, z, phase in self.starfield_stars:
            sx, sy = cx + x / z * scale, cy + y / z * scale
            if not (-10 < sx < width + 10 and -10 < sy < height + 10):
                continue
            near = 1.0 - z / STARFIELD_FAR      # 0 far .. 1 near
            bright = near ** 1.5
            if self.starfield_twinkle:
                bright *= 1.0 - 0.6 * treble * (0.5 + 0.5 * math.sin(phase))
            r, g, b = self.kind_color(max(bass, near * 0.6), near)
            cr.set_source_rgba(r, g, b, min(1.0, 0.15 + bright))
            width_px = size * (0.5 + 2.5 * near)
            # Streak: from where the star was a moment ago.
            back = z + travel * streak * 4
            if streak and travel > 0:
                tx, ty = cx + x / back * scale, cy + y / back * scale
                cr.set_line_width(width_px)
                cr.move_to(tx, ty)
                cr.line_to(sx, sy)
                cr.stroke()
            else:
                cr.arc(sx, sy, width_px / 2, 0, 2 * math.pi)
                cr.fill()
