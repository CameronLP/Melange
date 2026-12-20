# kinds/dynamics.py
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


"""Dynamics Meter: how squashed or dynamic the music is right now -
the peak-to-average ratio (peak level over RMS level, in dB) across the
last Window seconds. Heavily compressed masters sit around 5-7 dB,
dynamic ones 12 dB and up. Read per chunk (dynamics_hear)."""

import math
import time
from collections import deque

# The scale's top: anything more dynamic than this reads as full.
DYNAMICS_MAX_DB = 20.0
DYNAMICS_HISTORY_SECONDS = 60.0


class DynamicsMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_dynamics_state(self):

        self.dynamics_window = 3.0        # seconds measured over
        self.dynamics_show_history = True
        self.dynamics_chunks = deque()    # (time, peak, sum of squares, samples)
        self.dynamics_history = deque()   # (time, ratio dB)
        self.dynamics_ratio = None
        self.dynamics_peak_db = None
        self.dynamics_rms_db = None

        if self.kind == "dynamics":
            self.color_style = "classic"
            self.show_labels = True

    def dynamics_hear(self, left, right, mono):

        count = len(left)
        if not count:
            return
        now = time.monotonic()
        peak = max(max(left), -min(left), max(right), -min(right))
        squares = math.sumprod(left, left) + math.sumprod(right, right)
        chunks = self.dynamics_chunks
        chunks.append((now, peak, squares, count * 2))
        while chunks and chunks[0][0] < now - self.dynamics_window:
            chunks.popleft()

        total = sum(c[3] for c in chunks)
        mean_square = sum(c[2] for c in chunks) / max(1, total)
        top = max(c[1] for c in chunks)
        # Below ~-60 dBFS it's silence: no reading rather than nonsense.
        if mean_square < 1e-6 or top < 1e-3:
            self.dynamics_ratio = None
            self.dynamics_peak_db = self.dynamics_rms_db = None
            return

        self.dynamics_peak_db = 20 * math.log10(top)
        self.dynamics_rms_db = 10 * math.log10(mean_square)
        self.dynamics_ratio = self.dynamics_peak_db - self.dynamics_rms_db
        history = self.dynamics_history
        history.append((now, self.dynamics_ratio))
        while history and history[0][0] < now - DYNAMICS_HISTORY_SECONDS:
            history.popleft()

    def dynamics_reset(self):

        self.dynamics_chunks.clear()
        self.dynamics_history.clear()
        self.dynamics_ratio = None
        self.dynamics_peak_db = self.dynamics_rms_db = None

    def dynamics_color(self, ratio):

        frac = max(0.0, min(1.0, ratio / DYNAMICS_MAX_DB))
        # Classic: squashed is red, dynamic green (level 1 = red).
        return self.kind_color(1.0 - frac, frac, (0.5, 0.7))

    @staticmethod
    def dynamics_verdict(ratio):

        if ratio < 6:
            return "Very compressed"
        if ratio < 9:
            return "Compressed"
        if ratio < 13:
            return "Moderate"
        return "Dynamic"

    def draw_dynamics(self, cr, width, height):

        self.paint_background(cr)

        margin = 10
        ratio = self.dynamics_ratio
        history = self.dynamics_show_history and height > 110
        meter_h = 14
        text_h = 34 if self.show_labels and height > 70 else 0
        x0, x1 = margin, width - margin

        y = margin
        if text_h:
            cr.select_font_face("sans-serif", 0, 1)
            cr.set_font_size(min(26, height * 0.16))
            text = f"{ratio:.1f} dB" if ratio is not None else "—"
            cr.set_source_rgba(*self.canvas_foreground_rgba(0.95))
            extents = cr.text_extents(text)
            cr.move_to(x0, y + extents.height)
            cr.show_text(text)
            if ratio is not None:
                verdict = self.dynamics_verdict(ratio)
                self.draw_text_label(cr, x0 + extents.width + 10, y + extents.height, verdict)
                if self.dynamics_peak_db is not None and width > 260:
                    detail = f"peak {self.dynamics_peak_db:.1f}  rms {self.dynamics_rms_db:.1f} dBFS"
                    self.draw_text_label(cr, x1 - self.label_width(cr, detail), y + 10, detail)
            y += text_h

        # The meter: 0 .. DYNAMICS_MAX_DB, coloured by where it sits.
        bar_h = (height - y - margin) if not history else meter_h
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.rectangle(x0, y, x1 - x0, bar_h)
        cr.fill()
        if ratio is not None:
            frac = max(0.0, min(1.0, ratio / DYNAMICS_MAX_DB))
            cr.set_source_rgb(*self.dynamics_color(ratio))
            cr.rectangle(x0, y, (x1 - x0) * frac, bar_h)
            cr.fill()
        if self.show_labels:
            cr.set_source_rgba(1, 1, 1, 0.3)
            cr.set_line_width(1)
            for db in (6, 9, 13):
                x = round(x0 + (x1 - x0) * db / DYNAMICS_MAX_DB) + 0.5
                cr.move_to(x, y)
                cr.line_to(x, y + bar_h)
            cr.stroke()
        y += bar_h + 8

        if not history:
            return

        # History: the ratio over the last minute, newest at the right.
        top, bottom = y, height - margin
        graph_h = bottom - top
        if graph_h < 10:
            return
        now = time.monotonic()
        cr.set_source_rgba(1, 1, 1, 0.05)
        cr.rectangle(x0, top, x1 - x0, graph_h)
        cr.fill()
        cr.set_line_width(2)
        previous = None
        for t, value in self.dynamics_history:
            x = x1 - (now - t) / DYNAMICS_HISTORY_SECONDS * (x1 - x0)
            point = (x, bottom - graph_h * max(0.0, min(1.0, value / DYNAMICS_MAX_DB)))
            if previous is not None and point[0] - previous[0] < 20:
                cr.set_source_rgb(*self.dynamics_color(value))
                cr.move_to(*previous)
                cr.line_to(*point)
                cr.stroke()
            previous = point
        if self.show_labels:
            self.draw_text_label(cr, x0 + 2, top + 11, f"{DYNAMICS_MAX_DB:.0f} dB")
            self.draw_text_label(cr, x0 + 2, bottom - 3, "1 min")
