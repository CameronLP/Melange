# kinds/terrain.py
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


"""Audio Terrain: flying low over a landscape made of the recent
spectrum - each new ridge on the horizon is the sound right now (bass
in the middle, treble out to both sides), and it rolls toward you.
Optional sun on the horizon that swells with the bass. Animated."""

import math
import time
from collections import deque

import cairo

from melange.aux_common import band_level, log_bands

TERRAIN_FAR = 10.0
TERRAIN_NEAR = 1.0


class TerrainMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_terrain_state(self):

        self.terrain_rows = 28
        self.terrain_speed = 1.0
        self.terrain_height = 1.0
        self.terrain_filled = True
        self.terrain_sun = True
        self.terrain_ridges = deque()     # [z, levels]
        self.terrain_levels = []
        self.terrain_bass = 0.0
        self.terrain_spawn_due = 0.0
        self.terrain_last_time = 0.0

        if self.kind == "terrain":
            self.num_bars = 16
            self.color_style = "gradient"
            self.freq_min = 30.0
            self.freq_max = 12000.0

    def terrain_reset(self):

        self.terrain_ridges.clear()
        self.terrain_levels = []
        self.terrain_bass = 0.0

    def terrain_active(self):

        return self.audio_is_fresh() or any(
            max(levels, default=0.0) > 0.02 for _, levels in self.terrain_ridges
        )

    def terrain_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.terrain_last_time, now)
        self.terrain_last_time = now

        count = self.num_bars
        if len(self.terrain_levels) != count:
            self.terrain_levels = [0.0] * count
            self.terrain_ridges.clear()

        magnitudes = self.fresh_magnitudes()
        fall = self.decay ** (dt * 30)
        for i, (f_lo, f_hi) in enumerate(log_bands(self.freq_min, self.freq_max, count)):
            level = band_level(magnitudes, f_lo, f_hi) if magnitudes else 0.0
            self.terrain_levels[i] = max(level, self.terrain_levels[i] * fall)
        bass = band_level(magnitudes, 30, 150) if magnitudes else 0.0
        self.terrain_bass = max(bass, self.terrain_bass * fall)

        speed = 3.0 * self.terrain_speed
        for ridge in self.terrain_ridges:
            ridge[0] -= speed * dt
        while self.terrain_ridges and self.terrain_ridges[0][0] < TERRAIN_NEAR:
            self.terrain_ridges.popleft()

        spacing = (TERRAIN_FAR - TERRAIN_NEAR) / max(6, int(self.terrain_rows))
        self.terrain_spawn_due -= speed * dt
        if self.terrain_spawn_due <= 0 or not self.terrain_ridges:
            self.terrain_ridges.append([TERRAIN_FAR, list(self.terrain_levels)])
            self.terrain_spawn_due = spacing

    def draw_terrain(self, cr, width, height):

        self.paint_background(cr)
        self.terrain_step()

        horizon = height * 0.42
        cx = width / 2
        # Camera height above the ground, in world units; the ground at
        # depth z sits (camera / z) * focal below the horizon.
        camera = 0.6
        focal = height * 0.55 / camera * TERRAIN_NEAR
        spread = width * 0.75

        if self.terrain_sun:
            self.draw_terrain_sun(cr, cx, horizon, min(width, height) * (0.16 + 0.06 * self.terrain_bass))

        count = self.num_bars
        # Bass in the middle, treble out to both sides.
        columns = list(reversed(range(count))) + list(range(count))
        xs = [(-1 + 2 * k / (len(columns) - 1)) for k in range(len(columns))]

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        for z, levels in reversed(self.terrain_ridges):
            if len(levels) != count:
                continue
            depth = (z - TERRAIN_NEAR) / (TERRAIN_FAR - TERRAIN_NEAR)   # 0 near .. 1 far
            ground = horizon + camera * focal / z
            points = []
            for x, column in zip(xs, columns):
                lift = min(1.0, levels[column]) * self.terrain_height * 0.9
                # Hills rise more toward the edges: a valley you fly down.
                lift *= 0.55 + 0.45 * abs(x)
                points.append((cx + x * spread / z * 1.6, ground - lift * focal / z))
            if self.terrain_filled:
                # Hide the ridges behind this one.
                cr.move_to(points[0][0], height + 2)
                for p in points:
                    cr.line_to(*p)
                cr.line_to(points[-1][0], height + 2)
                cr.close_path()
                self.fill_with_background(cr)
            loud = sum(levels) / count
            r, g, b = self.kind_color(min(1.0, loud * 1.8), 1.0 - depth)
            cr.set_source_rgba(r, g, b, 0.25 + 0.75 * (1.0 - depth) ** 0.7)
            cr.set_line_width(max(0.7, 2.2 * TERRAIN_NEAR / z * 1.5))
            cr.move_to(*points[0])
            for p in points[1:]:
                cr.line_to(*p)
            cr.stroke()

    def draw_terrain_sun(self, cr, cx, horizon, radius):

        top = self.kind_color(1.0, 1.0)
        bottom = self.kind_color(0.4, 0.55)
        gradient = cairo.LinearGradient(0, horizon - radius, 0, horizon)
        gradient.add_color_stop_rgb(0, *top)
        gradient.add_color_stop_rgb(1, *bottom)
        cr.save()
        cr.rectangle(cx - radius - 2, horizon - radius - 2, radius * 2 + 4, radius + 2)
        cr.clip()
        cr.set_source(gradient)
        cr.arc(cx, horizon, radius, math.pi, 2 * math.pi)
        cr.fill()
        cr.restore()
        # Stripes cut across the lower half, the classic look.
        for k in range(4):
            y = horizon - radius * (0.12 + 0.13 * k)
            cr.rectangle(cx - radius, y, radius * 2, max(1.0, radius * 0.035 * (4 - k)))
        self.fill_with_background(cr)
