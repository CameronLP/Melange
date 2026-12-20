# kinds/tunnel.py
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


"""Tunnel: the spectrum as rings flying toward you - each new ring is
the sound right now, bulging outward where it's loud (bass at the top,
treble at the bottom, mirrored left/right), and the older ones carry
the recent past toward the viewer. Animated (ANIMATED_AUX_KINDS)."""

import math
import time
from collections import deque

import cairo

from melange.aux_common import band_level, log_bands

TUNNEL_FAR = 12.0     # depth new rings appear at
TUNNEL_NEAR = 0.9     # gone once they pass this


class TunnelMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_tunnel_state(self):

        self.tunnel_rings = 24
        self.tunnel_speed = 1.0
        self.tunnel_bulge = 1.0
        self.tunnel_twist = 15.0          # degrees per second
        self.tunnel_filled = True
        self.tunnel_slices = deque()      # [z, levels]
        self.tunnel_levels = []
        self.tunnel_angle = 0.0
        self.tunnel_last_time = 0.0
        self.tunnel_spawn_due = 0.0

        if self.kind == "tunnel":
            self.num_bars = 24
            self.color_style = "gradient"
            self.freq_min = 30.0
            self.freq_max = 12000.0

    def tunnel_reset(self):

        self.tunnel_slices.clear()
        self.tunnel_levels = []

    def tunnel_active(self):

        if self.audio_is_fresh():
            return True
        # Fly on until the loud rings have passed, then rest.
        return any(max(levels, default=0.0) > 0.02 for _, levels in self.tunnel_slices)

    def tunnel_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.tunnel_last_time, now)
        self.tunnel_last_time = now

        count = self.num_bars
        if len(self.tunnel_levels) != count:
            self.tunnel_levels = [0.0] * count
            self.tunnel_slices.clear()

        magnitudes = self.fresh_magnitudes()
        fall = self.decay ** (dt * 30)
        bands = log_bands(self.freq_min, self.freq_max, count)
        for i, (f_lo, f_hi) in enumerate(bands):
            level = band_level(magnitudes, f_lo, f_hi) if magnitudes else 0.0
            self.tunnel_levels[i] = max(level, self.tunnel_levels[i] * fall)

        speed = 4.0 * self.tunnel_speed
        for ring in self.tunnel_slices:
            ring[0] -= speed * dt
        while self.tunnel_slices and self.tunnel_slices[0][0] < TUNNEL_NEAR:
            self.tunnel_slices.popleft()

        spacing = (TUNNEL_FAR - TUNNEL_NEAR) / max(4, int(self.tunnel_rings))
        self.tunnel_spawn_due -= speed * dt
        if self.tunnel_spawn_due <= 0 or not self.tunnel_slices:
            self.tunnel_slices.append([TUNNEL_FAR, list(self.tunnel_levels)])
            self.tunnel_spawn_due = spacing

        self.tunnel_angle = (self.tunnel_angle + math.radians(self.tunnel_twist) * dt) % (2 * math.pi)

    def draw_tunnel(self, cr, width, height):

        self.paint_background(cr)
        self.tunnel_step()

        cx, cy = width / 2, height / 2
        base = math.hypot(width, height) / 2 * 0.55
        count = self.num_bars

        # Mirrored around the ring: band 0 (bass) at the top, treble at
        # the bottom, both sides - 2 * count points.
        angles = [-math.pi / 2 + math.pi * (i + 0.5) / count for i in range(count)]
        angles += [-math.pi / 2 - math.pi * (i + 0.5) / count for i in reversed(range(count))]
        order = list(range(count)) + list(reversed(range(count)))

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        # Far to near, so nearer rings draw over farther ones.
        for z, levels in reversed(self.tunnel_slices):
            if len(levels) != count:
                continue
            scale = base * TUNNEL_NEAR / z * 1.6
            depth = (z - TUNNEL_NEAR) / (TUNNEL_FAR - TUNNEL_NEAR)   # 0 near .. 1 far
            fade = (1.0 - depth) ** 0.8
            twist = self.tunnel_angle + depth * 0.6
            loudness = sum(levels) / count

            cr.new_path()
            for k, (a, i) in enumerate(zip(angles, order)):
                radius = scale * (1.0 + 0.45 * self.tunnel_bulge * min(1.0, levels[i]))
                x = cx + radius * math.cos(a + twist)
                y = cy + radius * math.sin(a + twist)
                if k == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            cr.close_path()

            r, g, b = self.kind_color(min(1.0, loudness * 1.6), 1.0 - depth)
            if self.tunnel_filled:
                cr.set_source_rgba(r, g, b, 0.10 * fade)
                cr.fill_preserve()
            cr.set_source_rgba(r, g, b, 0.15 + 0.85 * fade)
            cr.set_line_width(max(0.6, 2.5 * TUNNEL_NEAR / z * 2))
            cr.stroke()
