# kinds/bloom.py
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


"""Spectral Bloom: soft glowing blobs, one per frequency band, drifting
slowly on their own paths and swelling and brightening with their band.
Drawn additively, so where they overlap they glow. Ambient, but every
blob is its band's level right now. Animated (ANIMATED_AUX_KINDS)."""

import math
import time

import cairo

from melange.aux_common import band_level, log_bands


class BloomMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_bloom_state(self):

        self.bloom_size = 1.0
        self.bloom_drift = 1.0
        self.bloom_softness = 0.6
        self.bloom_levels = []
        self.bloom_clock = 0.0
        self.bloom_last_time = 0.0

        if self.kind == "bloom":
            self.num_bars = 10
            self.color_style = "gradient"
            self.freq_min = 30.0
            self.freq_max = 14000.0

    def bloom_reset(self):

        self.bloom_levels = []

    def bloom_active(self):

        # Keeps drifting while there's sound or a blob still glowing.
        return self.audio_is_fresh() or max(self.bloom_levels, default=0.0) > 0.01

    def bloom_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.bloom_last_time, now)
        self.bloom_last_time = now
        self.bloom_clock += dt * self.bloom_drift

        count = self.num_bars
        if len(self.bloom_levels) != count:
            self.bloom_levels = [0.0] * count
        magnitudes = self.fresh_magnitudes()
        fall = self.decay ** (dt * 30)
        for i, (f_lo, f_hi) in enumerate(log_bands(self.freq_min, self.freq_max, count)):
            level = band_level(magnitudes, f_lo, f_hi) if magnitudes else 0.0
            self.bloom_levels[i] = max(level, self.bloom_levels[i] * fall)

    def draw_bloom(self, cr, width, height):

        self.paint_background(cr)
        self.bloom_step()

        count = len(self.bloom_levels)
        side = min(width, height)
        t = self.bloom_clock
        cr.save()
        cr.set_operator(cairo.OPERATOR_ADD)
        for i, level in enumerate(self.bloom_levels):
            if level < 0.01:
                continue
            # Each blob wanders on its own slow Lissajous path; the bass
            # ones stay nearer the middle.
            phase = i * 2.399963                  # golden angle: spread out
            reach = 0.18 + 0.3 * (i / max(1, count - 1))
            x = width / 2 + width * reach * math.sin(t * (0.13 + 0.017 * i) + phase)
            y = height / 2 + height * reach * math.cos(t * (0.11 + 0.023 * i) + phase * 1.7)
            radius = side * (0.06 + 0.22 * level) * self.bloom_size * (1.4 - 0.6 * i / max(1, count - 1))
            r, g, b = self.kind_color(level, i / max(1, count - 1))
            glow = cairo.RadialGradient(x, y, 0, x, y, radius)
            core = max(0.0, min(0.95, 1.0 - self.bloom_softness))
            glow.add_color_stop_rgba(0.0, r, g, b, 0.35 + 0.6 * level)
            glow.add_color_stop_rgba(core, r, g, b, (0.35 + 0.6 * level) * 0.6)
            glow.add_color_stop_rgba(1.0, r, g, b, 0.0)
            cr.set_source(glow)
            cr.arc(x, y, radius, 0, 2 * math.pi)
            cr.fill()
        cr.restore()
