# kinds/rings.py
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


"""Frequency Rings: concentric rings from the bass in the middle to the
treble outside, each swelling and brightening with its own band."""

import math

from melange.aux_common import band_level, log_bands

RINGS_STYLE_CHOICES = [("rings", "Rings"), ("discs", "Discs")]


def short_hz(f):

    return f"{f / 1000:.1f}k".replace(".0k", "k") if f >= 1000 else f"{f:.0f}"


class RingsMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_rings_state(self):

        self.rings_count = 5
        self.rings_style = "rings"
        self.rings_swell = 1.0
        self.rings_levels = []

        if self.kind == "rings":
            self.color_style = "gradient"
            self.freq_min = 30.0
            self.freq_max = 16000.0

    def rings_reset(self):

        self.rings_levels = []

    def update_rings_levels(self):

        count = int(self.rings_count)
        if len(self.rings_levels) != count:
            self.rings_levels = [0.0] * count
        if len(self.spectrum_buffer) < self.spectrum_buffer.maxlen:
            return
        magnitudes = self.current_magnitudes()
        for i, (f_lo, f_hi) in enumerate(log_bands(self.freq_min, self.freq_max, count)):
            level = band_level(magnitudes, f_lo, f_hi)
            self.rings_levels[i] = max(level, self.rings_levels[i] * self.decay)

    def draw_rings(self, cr, width, height):

        self.paint_background(cr)
        self.update_rings_levels()

        count = len(self.rings_levels)
        cx, cy = width / 2, height / 2
        outer = max(8.0, min(width, height) / 2 - 6)
        slot = outer / (count + 0.5)
        bands = log_bands(self.freq_min, self.freq_max, count)

        def color(i, level):
            return self.kind_color(level, i / max(1, count - 1))

        if self.rings_style == "discs":
            # Largest (treble) first, so the bass disc sits on top.
            for i in reversed(range(count)):
                level = min(1.0, self.rings_levels[i])
                radius = slot * (i + 1) * (0.75 + 0.35 * level * self.rings_swell)
                r, g, b = color(i, level)
                cr.set_source_rgba(r, g, b, 0.25 + 0.75 * level)
                cr.arc(cx, cy, radius, 0, 2 * math.pi)
                cr.fill()
                cr.set_source_rgba(0, 0, 0, 0.25)
                cr.set_line_width(1)
                cr.arc(cx, cy, radius, 0, 2 * math.pi)
                cr.stroke()
        else:
            for i in range(count):
                level = min(1.0, self.rings_levels[i])
                radius = slot * (i + 0.75) + slot * 0.25 * level * self.rings_swell
                thickness = max(1.0, slot * (0.12 + 0.7 * level * self.rings_swell))
                r, g, b = color(i, level)
                cr.set_line_width(slot * 0.85)
                cr.set_source_rgba(r, g, b, 0.06)
                cr.arc(cx, cy, slot * (i + 0.75), 0, 2 * math.pi)
                cr.stroke()
                cr.set_line_width(thickness)
                cr.set_source_rgba(r, g, b, 0.3 + 0.7 * level)
                cr.arc(cx, cy, radius, 0, 2 * math.pi)
                cr.stroke()

        if self.show_labels:
            for i, (f_lo, f_hi) in enumerate(bands):
                text = f"{short_hz(f_lo)}–{short_hz(f_hi)}"
                y = cy - slot * (i + 0.75) + 4
                self.draw_text_label(cr, cx - self.label_width(cr, text) / 2, y, text)
