# kinds/fountain.py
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


"""Particle Fountain: a continuous spray whose height follows the bass,
how many follows the mids, and sparks fly off with the treble. Every
frame launches particles from the levels right now - nothing waits for
a detected beat. Animated (ANIMATED_AUX_KINDS)."""

import math
import random
import time

from melange.aux_common import band_level

FOUNTAIN_BASS = (30.0, 150.0)
FOUNTAIN_MIDS = (150.0, 2500.0)
FOUNTAIN_TREBLE = (4000.0, 14000.0)
FOUNTAIN_MAX_PARTICLES = 1500

# Particle fields (lists, mutated in place).
X, Y, VX, VY, AGE, LIFE, SIZE, R, G, B, SPARK = range(11)


class FountainMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_fountain_state(self):

        self.fountain_rate = 1.0
        self.fountain_height = 1.0
        self.fountain_gravity = 1.0
        self.fountain_size = 1.0
        self.fountain_nozzles = 1
        self.fountain_sparks = True
        self.fountain_particles = []
        self.fountain_levels = [0.0, 0.0, 0.0]   # bass, mids, treble
        self.fountain_due = 0.0
        self.fountain_spark_due = 0.0
        self.fountain_last_time = 0.0

        if self.kind == "fountain":
            self.color_style = "gradient"
            self.decay = 0.8

    def fountain_reset(self):

        self.fountain_particles = []
        self.fountain_levels = [0.0, 0.0, 0.0]

    def fountain_active(self):

        return self.audio_is_fresh() or bool(self.fountain_particles)

    def fountain_step(self, width, height):

        now = time.monotonic()
        dt = self.frame_dt(self.fountain_last_time, now)
        self.fountain_last_time = now

        magnitudes = self.fresh_magnitudes()
        fall = self.decay ** (dt * 30)
        for i, band in enumerate((FOUNTAIN_BASS, FOUNTAIN_MIDS, FOUNTAIN_TREBLE)):
            level = band_level(magnitudes, *band) if magnitudes else 0.0
            self.fountain_levels[i] = max(level, self.fountain_levels[i] * fall)
        bass, mids, treble = self.fountain_levels

        gravity = height * 2.4 * self.fountain_gravity
        particles = self.fountain_particles

        # Move, age, drop the dead and the fallen.
        alive = []
        for p in particles:
            p[AGE] += dt
            if p[AGE] >= p[LIFE]:
                continue
            p[VY] += gravity * dt * (0.35 if p[SPARK] else 1.0)
            p[X] += p[VX] * dt
            p[Y] += p[VY] * dt
            if p[Y] > height + 10:
                continue
            alive.append(p)
        particles = self.fountain_particles = alive

        if magnitudes is None:
            return

        nozzles = max(1, int(self.fountain_nozzles))
        size = max(1.5, min(width, height) / 85) * self.fountain_size
        loud = max(bass, mids)

        # Droplets: the bass sets how high (launch speed for that
        # height under this gravity), the mids how many.
        rate = self.fountain_rate * (10 + 300 * mids + 120 * bass) * (loud > 0.03)
        self.fountain_due += rate * dt
        while self.fountain_due >= 1 and len(particles) < FOUNTAIN_MAX_PARTICLES:
            self.fountain_due -= 1
            nozzle = random.randrange(nozzles)
            x = width * (nozzle + 1) / (nozzles + 1)
            reach = height * (0.2 + 0.7 * bass) * self.fountain_height * random.uniform(0.85, 1.05)
            speed = math.sqrt(2 * gravity * max(1.0, reach))
            angle = math.radians(random.gauss(0, 6 + 10 * mids))
            r, g, b = self.kind_color(loud, min(1.0, reach / max(1.0, height * self.fountain_height)))
            particles.append([
                x, height, speed * math.sin(angle), -speed * math.cos(angle),
                0.0, random.uniform(1.2, 2.2), size * random.uniform(0.7, 1.3),
                r, g, b, False,
            ])
        self.fountain_due = min(self.fountain_due, 1.0)

        # Sparks: the treble throws off small, quick, bright ones from
        # the tops of the jets.
        if self.fountain_sparks:
            self.fountain_spark_due += self.fountain_rate * 220 * max(0.0, treble - 0.05) * dt
            while self.fountain_spark_due >= 1 and len(particles) < FOUNTAIN_MAX_PARTICLES:
                self.fountain_spark_due -= 1
                nozzle = random.randrange(nozzles)
                x = width * (nozzle + 1) / (nozzles + 1)
                top = height - height * (0.2 + 0.7 * bass) * self.fountain_height
                angle = random.uniform(0, 2 * math.pi)
                speed = height * random.uniform(0.3, 0.9) * (0.5 + treble)
                r, g, b = self.kind_color(treble, 1.0)
                particles.append([
                    x + random.gauss(0, 6), top + random.gauss(0, 10),
                    speed * math.cos(angle), speed * math.sin(angle) - height * 0.3,
                    0.0, random.uniform(0.25, 0.6), size * 0.45,
                    min(1.0, r + 0.4), min(1.0, g + 0.4), min(1.0, b + 0.4), True,
                ])
            self.fountain_spark_due = min(self.fountain_spark_due, 1.0)

    def draw_fountain(self, cr, width, height):

        self.paint_background(cr)
        self.fountain_step(width, height)

        tau = 2 * math.pi
        for p in self.fountain_particles:
            t = p[AGE] / p[LIFE]
            alpha = (1.0 - t) ** (1.6 if p[SPARK] else 0.8)
            cr.set_source_rgba(p[R], p[G], p[B], alpha)
            cr.arc(p[X], p[Y], p[SIZE] * (1.0 - 0.4 * t), 0, tau)
            cr.fill()
