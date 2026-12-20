# kinds/loudness.py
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


"""Loudness History: short-term loudness scrolling past, so the song's
shape shows - build-ups, drops, quiet verses. Averaged power (both
channels) over Averaging seconds, in dB below full scale, one reading
per audio chunk (loudness_hear), so a low Frame Rate loses nothing."""

import math
import time
from collections import deque

from melange.aux_common import SAMPLE_RATE

LOUDNESS_STYLE_CHOICES = [("mirrored", "Mirrored"), ("filled", "Filled"), ("line", "Line")]
LOUDNESS_FLOOR_DB = -60.0
# Readings kept: the longest History at ~50 chunks a second.
LOUDNESS_MAX_READINGS = 60 * 50


class LoudnessMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_loudness_state(self):

        self.loudness_style = "mirrored"
        self.loudness_seconds = 20.0      # history shown
        self.loudness_window = 0.4        # averaging, seconds
        self.loudness_power = 0.0
        self.loudness_readings = deque(maxlen=LOUDNESS_MAX_READINGS)
        self.loudness_last_hear = 0.0

        if self.kind == "loudness":
            self.color_style = "classic"
            self.show_labels = True

    def loudness_hear(self, left, right, mono):

        count = len(left)
        if not count:
            return
        power = (math.sumprod(left, left) + math.sumprod(right, right)) / (2 * count)

        now = time.monotonic()
        dt = count / SAMPLE_RATE
        # Exponential average over loudness_window: a smoothed
        # "short-term" loudness rather than each chunk's own jitter.
        k = 1.0 - math.exp(-dt / max(0.02, self.loudness_window))
        self.loudness_power += (power - self.loudness_power) * k
        db = 10 * math.log10(max(self.loudness_power, 1e-9))
        self.loudness_readings.append((now, max(LOUDNESS_FLOOR_DB, db)))
        self.loudness_last_hear = now

    def loudness_reset(self):

        self.loudness_power = 0.0
        self.loudness_readings.clear()

    @staticmethod
    def loudness_frac(db):

        return max(0.0, min(1.0, (db - LOUDNESS_FLOOR_DB) / -LOUDNESS_FLOOR_DB))

    def draw_loudness(self, cr, width, height):

        self.paint_background(cr)

        margin = 8
        label_room = 30 if self.show_labels else 0
        x0, x1 = margin + label_room, width - margin
        top, bottom = margin, height - margin
        graph_w = max(1.0, x1 - x0)
        graph_h = max(1.0, bottom - top)

        if self.show_labels:
            for db in (0, -12, -24, -36, -48):
                frac = self.loudness_frac(db)
                if self.loudness_style == "mirrored":
                    ys = [top + graph_h / 2 * (1 - frac), top + graph_h / 2 * (1 + frac)] if db else [top, bottom]
                else:
                    ys = [bottom - graph_h * frac]
                cr.set_source_rgba(1, 1, 1, 0.08)
                cr.set_line_width(1)
                for y in ys:
                    cr.move_to(x0, round(y) + 0.5)
                    cr.line_to(x1, round(y) + 0.5)
                cr.stroke()
                if self.loudness_style != "mirrored" or db:
                    self.draw_text_label(cr, margin, ys[0] + 4, f"{db}")

        # Silence after the readings stop: scroll on with nothing.
        now = time.monotonic()
        start = now - self.loudness_seconds
        columns = max(1, int(graph_w))
        heights = [None] * columns
        for t, db in self.loudness_readings:
            if t < start:
                continue
            column = min(columns - 1, int((t - start) / self.loudness_seconds * columns))
            frac = self.loudness_frac(db)
            if heights[column] is None or frac > heights[column]:
                heights[column] = frac

        # More pixels than readings: carry each reading across the
        # columns up to the next one, but not across a real gap
        # (paused audio) longer than ~0.15 s.
        max_gap = max(1, int(0.15 * columns / self.loudness_seconds) + 1)
        last, last_i = None, -max_gap - 1
        for i in range(columns):
            if heights[i] is not None:
                last, last_i = heights[i], i
            elif i - last_i <= max_gap:
                heights[i] = last

        mid = top + graph_h / 2
        step = graph_w / columns
        if self.loudness_style == "line":
            cr.set_line_width(2)
            previous = None
            for i, frac in enumerate(heights):
                if frac is None:
                    previous = None
                    continue
                point = (x0 + i * step, bottom - graph_h * frac)
                if previous is not None:
                    cr.set_source_rgb(*self.kind_color(frac, frac, (0.7, 0.88)))
                    cr.move_to(*previous)
                    cr.line_to(*point)
                    cr.stroke()
                previous = point
        else:
            bar = max(1.0, step)
            for i, frac in enumerate(heights):
                if not frac:
                    continue
                cr.set_source_rgb(*self.kind_color(frac, frac, (0.7, 0.88)))
                x = x0 + i * step
                if self.loudness_style == "mirrored":
                    half = graph_h / 2 * frac
                    cr.rectangle(x, mid - half, bar, half * 2)
                else:
                    cr.rectangle(x, bottom - graph_h * frac, bar, graph_h * frac)
                cr.fill()

        if self.show_labels and self.loudness_readings:
            current = self.loudness_readings[-1][1]
            text = f"{current:.1f} dB" if now - self.loudness_last_hear < 0.5 else "—"
            self.draw_text_label(cr, x1 - self.label_width(cr, text) - 2, top + 12, text)
