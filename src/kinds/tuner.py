# kinds/tuner.py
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


"""Tuner: the strongest note and how far it is from in tune, in cents.
Best on one instrument or voice at a time; on a full mix it follows
whatever dominates. Uses the Chromagram's 8192-point spectrum
(long_spectrum: 5.4 Hz bins), a harmonic product spectrum to pick the
fundamental rather than an overtone, then a parabola through the peak
for a fraction-of-a-bin frequency."""

import math
import statistics
from collections import deque

from melange.aux_common import SAMPLE_RATE
from melange.kinds.chroma import LONG_FFT_SIZE, NOTE_NAMES

TUNER_STYLE_CHOICES = [("needle", "Needle"), ("strip", "Strip")]
# Below this level (0..1, the Spectrum's scale) there's no note.
TUNER_GATE = 0.08


class TunerMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_tuner_state(self):

        self.tuner_style = "needle"
        self.tuner_reference = 440.0      # A4, Hz
        self.tuner_recent = deque(maxlen=5)
        self.tuner_frequency = None
        self.tuner_cents_shown = 0.0
        self.tuner_level = 0.0

        if self.kind == "tuner":
            self.color_style = "classic"
            self.show_labels = True
            self.freq_min = 40.0
            self.freq_max = 2000.0
            self.decay = 0.7

    def tuner_hear(self, left, right, mono):

        self.chroma_hear(left, right, mono)

    def tuner_reset(self):

        self.chroma_reset()
        self.tuner_recent.clear()
        self.tuner_frequency = None

    def detect_pitch(self, magnitudes):
        """(frequency Hz, level 0..1) of the fundamental, or (None, level)."""

        bin_hz = SAMPLE_RATE / LONG_FFT_SIZE
        lo = max(2, int(self.freq_min / bin_hz))
        hi = min(len(magnitudes) // 3 - 2, int(self.freq_max / bin_hz) + 1)
        if hi <= lo:
            return None, 0.0

        peak = max(magnitudes[lo:hi])
        level = math.sqrt(min(peak / (LONG_FFT_SIZE / 4), 1.0))
        if level < TUNER_GATE:
            return None, level

        # Harmonic product spectrum (in logs): a fundamental lines up
        # with its 2nd and 3rd harmonics; an overtone mostly doesn't.
        # The harmonics count half: unweighted, a pure tone's half
        # frequency (nothing there, the tone as its "2nd harmonic")
        # scored the same as the tone itself.
        floor = peak * 1e-4
        logs = [math.log(m + floor) for m in magnitudes]
        best, best_k = -math.inf, lo
        for k in range(lo, hi):
            score = logs[k] + 0.5 * (logs[2 * k] + logs[3 * k])
            if score > best:
                best, best_k = score, k

        # The HPS bin can sit next to the true peak: take the loudest
        # bin around it, then a parabola through its neighbours.
        # The parabola is through the log magnitudes: a Hann window's
        # peak is close to a Gaussian, which is a parabola in logs, so
        # this is several times more accurate - it matters at low notes,
        # where one bin is over a semitone wide (113 cents at E2).
        k = max(range(max(1, best_k - 1), best_k + 2), key=lambda i: magnitudes[i])
        a, b, c = (math.log(magnitudes[i] + floor) for i in (k - 1, k, k + 1))
        denominator = a - 2 * b + c
        offset = 0.5 * (a - c) / denominator if denominator else 0.0
        return (k + max(-0.5, min(0.5, offset))) * bin_hz, level

    def note_of(self, frequency):
        """(name, octave, cents off) for a frequency."""

        midi = 69 + 12 * math.log2(frequency / self.tuner_reference)
        nearest = round(midi)
        return NOTE_NAMES[nearest % 12], nearest // 12 - 1, (midi - nearest) * 100

    def update_tuner(self):

        magnitudes = self.long_spectrum()
        if magnitudes is None:
            return
        frequency, level = self.detect_pitch(magnitudes)
        self.tuner_level = max(level, self.tuner_level * self.decay)
        if frequency is None:
            self.tuner_recent.clear()
            self.tuner_frequency = None
            return
        self.tuner_recent.append(frequency)
        # Median of the last few readings: steady, but follows a new
        # note within a few chunks.
        self.tuner_frequency = statistics.median(self.tuner_recent)
        _, _, cents = self.note_of(self.tuner_frequency)
        self.tuner_cents_shown += (cents - self.tuner_cents_shown) * (1.0 - self.decay * 0.8)

    def tuner_color(self, cents):

        off = min(1.0, abs(cents) / 50)
        return self.kind_color(off, 0.5 + cents / 100, (0.2, 0.5))

    def draw_tuner(self, cr, width, height):

        self.paint_background(cr)
        self.update_tuner()

        frequency = self.tuner_frequency
        cents = self.tuner_cents_shown if frequency else 0.0
        color = self.tuner_color(cents) if frequency else (0.45, 0.45, 0.5)
        cx = width / 2

        if self.tuner_style == "strip":
            self.draw_tuner_strip(cr, width, height, cents, color, frequency is not None)
            note_y = height * 0.42
        else:
            self.draw_tuner_needle(cr, width, height, cents, color, frequency is not None)
            note_y = height - 8

        # The note itself.
        if frequency:
            name, octave, _ = self.note_of(frequency)
            text = f"{name}{octave}"
        else:
            text = "—"
        size = max(12.0, min(height * (0.3 if self.tuner_style == "strip" else 0.22), width * 0.22))
        cr.select_font_face("sans-serif", 0, 1)
        cr.set_font_size(size)
        extents = cr.text_extents(text)
        cr.set_source_rgb(*color)
        cr.move_to(cx - extents.width / 2 - extents.x_bearing, note_y)
        cr.show_text(text)

        if self.show_labels and frequency:
            detail = f"{frequency:.1f} Hz   {cents:+.0f} cents"
            self.draw_text_label(cr, cx - self.label_width(cr, detail) / 2, height - 6 if self.tuner_style == "strip" else 16, detail)

    def draw_tuner_needle(self, cr, width, height, cents, color, live):

        # Gauge in the upper part; the note name goes below the pivot.
        cx = width / 2
        cy = height * 0.6
        radius = max(10.0, min(width / 2 - 12, height * 0.48))
        span = math.radians(50)       # +-50 cents spans +-50 degrees

        cr.set_line_width(2)
        for mark in range(-50, 51, 10):
            a = -math.pi / 2 + span * mark / 50
            inner = radius * (0.86 if mark % 50 else 0.8)
            cr.set_source_rgba(*(self.tuner_color(mark) if mark == 0 else (1, 1, 1)), 0.9 if mark == 0 else 0.3)
            cr.move_to(cx + inner * math.cos(a), cy + inner * math.sin(a))
            cr.line_to(cx + radius * math.cos(a), cy + radius * math.sin(a))
            cr.stroke()

        if live:
            a = -math.pi / 2 + span * max(-50.0, min(50.0, cents)) / 50
            cr.set_source_rgb(*color)
            cr.set_line_width(3)
            cr.move_to(cx, cy)
            cr.line_to(cx + radius * 0.95 * math.cos(a), cy + radius * 0.95 * math.sin(a))
            cr.stroke()
        cr.set_source_rgba(1, 1, 1, 0.5)
        cr.arc(cx, cy, 4, 0, 2 * math.pi)
        cr.fill()

    def draw_tuner_strip(self, cr, width, height, cents, color, live):

        margin = 12
        x0, x1 = margin, width - margin
        y, h = height * 0.58, max(8.0, height * 0.14)
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.rectangle(x0, y, x1 - x0, h)
        cr.fill()
        cx = (x0 + x1) / 2
        # In-tune zone: +-5 cents.
        zone = (x1 - x0) / 2 * 5 / 50
        cr.set_source_rgba(*self.tuner_color(0), 0.35)
        cr.rectangle(cx - zone, y, zone * 2, h)
        cr.fill()
        if live:
            x = cx + (x1 - x0) / 2 * max(-50.0, min(50.0, cents)) / 50
            cr.set_source_rgb(*color)
            cr.rectangle(x - 3, y - 4, 6, h + 8)
            cr.fill()
        if self.show_labels:
            for mark, text in ((-50, "-50"), (0, "0"), (50, "+50")):
                x = cx + (x1 - x0) / 2 * mark / 50
                self.draw_text_label(cr, x - self.label_width(cr, text) / 2, y + h + 14, text)
