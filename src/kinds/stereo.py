# kinds/stereo.py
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


"""Stereo Field: where each part of the sound sits between the
speakers. One dot per frequency band (low at the bottom), placed left
to right by that band's balance between the channels, larger the louder
it is. Its own FFT per channel (stereo_hear keeps the buffers) - the
shared spectrum is the mono mix, which has no left or right."""

import math
from collections import deque

from melange.aux_common import FFT_SIZE, log_bands, spectrum_magnitudes, SAMPLE_RATE

STEREO_TRAIL = 6


class StereoMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_stereo_state(self):

        self.stereo_dot_size = 1.0
        self.stereo_trails = True
        self.stereo_left = deque(maxlen=FFT_SIZE)
        self.stereo_right = deque(maxlen=FFT_SIZE)
        self.stereo_levels = []
        self.stereo_pans = []
        self.stereo_history = deque(maxlen=STEREO_TRAIL)

        if self.kind == "stereo":
            self.num_bars = 32
            self.color_style = "gradient"
            self.show_labels = True
            self.freq_min = 40.0
            self.freq_max = 16000.0

    def stereo_hear(self, left, right, mono):

        self.stereo_left.extend(left)
        self.stereo_right.extend(right)

    def stereo_reset(self):

        self.stereo_left.clear()
        self.stereo_right.clear()
        self.stereo_levels = []
        self.stereo_pans = []
        self.stereo_history.clear()

    def update_stereo_field(self):

        count = self.num_bars
        if len(self.stereo_levels) != count:
            self.stereo_levels = [0.0] * count
            self.stereo_pans = [0.0] * count
            self.stereo_history.clear()

        if len(self.stereo_left) < FFT_SIZE:
            return

        left = spectrum_magnitudes(list(self.stereo_left))
        right = spectrum_magnitudes(list(self.stereo_right))
        bin_hz = SAMPLE_RATE / FFT_SIZE
        full = FFT_SIZE / 4

        for i, (f_lo, f_hi) in enumerate(log_bands(self.freq_min, self.freq_max, count)):
            lo = max(0, int(f_lo / bin_hz))
            hi = min(len(left), max(lo + 1, int(math.ceil(f_hi / bin_hz))))
            # Band energy per channel (sum of squares), so a band's
            # balance is its power balance, not its loudest bin's.
            e_left = sum(m * m for m in left[lo:hi])
            e_right = sum(m * m for m in right[lo:hi])
            total = e_left + e_right
            peak = max(max(left[lo:hi], default=0.0), max(right[lo:hi], default=0.0))
            level = math.sqrt(min(peak / full, 1.0))
            self.stereo_levels[i] = max(level, self.stereo_levels[i] * self.decay)
            if total > 1e-9:
                # Amplitude balance -1 (left) .. +1 (right).
                pan = (math.sqrt(e_right) - math.sqrt(e_left)) / (math.sqrt(e_right) + math.sqrt(e_left))
                # Quiet bands move their dot more gently.
                self.stereo_pans[i] += (pan - self.stereo_pans[i]) * (0.25 + 0.5 * level)

        self.stereo_history.append(list(zip(self.stereo_pans, self.stereo_levels)))

    def draw_stereo(self, cr, width, height):

        self.paint_background(cr)
        self.update_stereo_field()

        margin = 10
        label_room = 14 if self.show_labels else 0
        x0, x1 = margin, width - margin
        top, bottom = margin, height - margin - label_room
        cx = (x0 + x1) / 2
        half = (x1 - x0) / 2

        # Centre line and the L/R edges.
        cr.set_line_width(1)
        cr.set_source_rgba(1, 1, 1, 0.12)
        cr.move_to(round(cx) + 0.5, top)
        cr.line_to(round(cx) + 0.5, bottom)
        cr.stroke()
        cr.set_source_rgba(1, 1, 1, 0.05)
        for x in (x0 + half / 2, x1 - half / 2):
            cr.move_to(round(x) + 0.5, top)
            cr.line_to(round(x) + 0.5, bottom)
        cr.stroke()

        count = len(self.stereo_levels)
        if not count:
            return
        row = (bottom - top) / count
        dot = max(1.5, min(row * 0.6, 10.0)) * self.stereo_dot_size

        frames = list(self.stereo_history) if self.stereo_trails else self.stereo_history and [self.stereo_history[-1]]
        for age, frame in enumerate(frames or []):
            fade = (age + 1) / len(frames)
            for i, (pan, level) in enumerate(frame):
                if level < 0.02:
                    continue
                y = bottom - (i + 0.5) * row
                x = cx + pan * half
                r, g, b = self.kind_color(level, i / max(1, count - 1))
                newest = age == len(frames) - 1
                cr.set_source_rgba(r, g, b, (0.35 + 0.65 * level) * (1.0 if newest else 0.35 * fade))
                cr.arc(x, y, dot * (0.4 + 0.8 * level) * (1.0 if newest else 0.7), 0, 2 * math.pi)
                cr.fill()

        if self.show_labels:
            y = height - margin + 2
            self.draw_text_label(cr, x0, y, "L")
            self.draw_text_label(cr, cx - 3, y, "C")
            self.draw_text_label(cr, x1 - 8, y, "R")
            low = f"{self.freq_min:.0f} Hz"
            high = f"{self.freq_max / 1000:.0f} kHz" if self.freq_max >= 1000 else f"{self.freq_max:.0f} Hz"
            self.draw_text_label(cr, x0, bottom - 2, low)
            self.draw_text_label(cr, x0, top + 10, high)
