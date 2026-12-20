# kinds/pianoroll.py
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


"""Piano Roll: the notes being played, written onto a roll that scrolls
past a keyboard - the melody and chords over the last few seconds.
Each semitone's loudest bin in the Chromagram's 8192-point spectrum
(long_spectrum), read once per audio chunk (pianoroll_hear) so the
timing doesn't depend on the frame rate. Overtones show faintly above
loud notes; Sensitivity sets how quiet a note still counts."""

import math
import time
from collections import deque

from melange.aux_common import SAMPLE_RATE
from melange.kinds.chroma import LONG_FFT_SIZE, NOTE_NAMES, BLACK_KEYS

# "low-high" MIDI notes.
PIANOROLL_RANGE_CHOICES = [("48-96", "C3 to C7"), ("36-84", "C2 to C6"), ("36-96", "C2 to C7")]


class PianoRollMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_pianoroll_state(self):

        self.pianoroll_range = "48-96"
        self.pianoroll_seconds = 8.0
        self.pianoroll_sensitivity = 0.6
        self.pianoroll_columns = deque()   # (time, {midi: intensity})
        self.pianoroll_bins_key = None
        self.pianoroll_bins = {}

        if self.kind == "pianoroll":
            self.color_style = "gradient"
            self.show_labels = True

    def pianoroll_notes(self):

        try:
            low, high = (int(v) for v in str(self.pianoroll_range).split("-"))
        except ValueError:
            low, high = 48, 96
        return low, max(low + 12, high)

    def pianoroll_bin_ranges(self, low, high):
        """midi -> (first bin, last bin) within half a semitone."""

        if self.pianoroll_bins_key != (low, high):
            bin_hz = SAMPLE_RATE / LONG_FFT_SIZE
            ranges = {}
            for midi in range(low, high + 1):
                f = 440.0 * 2 ** ((midi - 69) / 12)
                lo = int(f * 2 ** (-0.5 / 12) / bin_hz + 0.5)
                hi = max(lo, int(f * 2 ** (0.5 / 12) / bin_hz))
                ranges[midi] = (lo, min(hi, LONG_FFT_SIZE // 2 - 1))
            self.pianoroll_bins, self.pianoroll_bins_key = ranges, (low, high)
        return self.pianoroll_bins

    def pianoroll_hear(self, left, right, mono):

        self.chroma_hear(left, right, mono)
        magnitudes = self.long_spectrum()
        if magnitudes is None:
            return
        now = time.monotonic()
        low, high = self.pianoroll_notes()
        peaks = {
            midi: max(magnitudes[lo:hi + 1])
            for midi, (lo, hi) in self.pianoroll_bin_ranges(low, high).items()
        }
        strongest = max(peaks.values(), default=0.0)
        full = LONG_FFT_SIZE / 4
        notes = {}
        # Silence or hiss: an empty column.
        if strongest > full * 0.003:
            # A note counts when it's within Sensitivity of the
            # loudest one (in dB, 0..30 dB below), and is a local peak
            # - the bins next door are leakage from it, not notes.
            floor_db = -6 - 30 * self.pianoroll_sensitivity
            for midi, value in peaks.items():
                if value <= 0:
                    continue
                db = 20 * math.log10(value / strongest)
                if db < floor_db:
                    continue
                if value < peaks.get(midi - 1, 0.0) or value < peaks.get(midi + 1, 0.0):
                    continue
                notes[midi] = 1.0 - db / floor_db
        columns = self.pianoroll_columns
        columns.append((now, notes))
        while columns and columns[0][0] < now - 60.0:
            columns.popleft()

    def pianoroll_reset(self):

        self.chroma_reset()
        self.pianoroll_columns.clear()

    def draw_pianoroll(self, cr, width, height):

        self.paint_background(cr)

        low, high = self.pianoroll_notes()
        rows = high - low + 1
        keys_w = 26 if width > 120 else 12
        x0, x1 = keys_w + 2, width - 4
        top, bottom = 4, height - 4
        row_h = (bottom - top) / rows

        def row_y(midi):
            return bottom - (midi - low + 1) * row_h

        # Keyboard and a faint lane per black key.
        for midi in range(low, high + 1):
            y = row_y(midi)
            black = midi % 12 in BLACK_KEYS
            cr.set_source_rgb(*((0.12, 0.12, 0.14) if black else (0.85, 0.85, 0.88)))
            cr.rectangle(2, y + 0.5, keys_w - 2, max(1.0, row_h - 1))
            cr.fill()
            if black:
                cr.set_source_rgba(1, 1, 1, 0.03)
                cr.rectangle(x0, y, x1 - x0, row_h)
                cr.fill()
            if midi % 12 == 0:
                cr.set_source_rgba(1, 1, 1, 0.12)
                cr.set_line_width(1)
                cr.move_to(x0, round(y + row_h) + 0.5)
                cr.line_to(x1, round(y + row_h) + 0.5)
                cr.stroke()
                if self.show_labels and row_h * 12 > 40:
                    self.draw_text_label(cr, x0 + 2, y + row_h - 2, f"C{midi // 12 - 1}")

        # Notes: newest at the right edge.
        now = time.monotonic()
        seconds = self.pianoroll_seconds
        span = x1 - x0
        columns = [c for c in self.pianoroll_columns if c[0] >= now - seconds]
        latest = {}
        for i, (t, notes) in enumerate(columns):
            x = x1 - (now - t) / seconds * span
            next_x = x1 - (now - columns[i + 1][0]) / seconds * span if i + 1 < len(columns) else x1
            w = max(1.0, next_x - x)
            for midi, intensity in notes.items():
                if not low <= midi <= high:
                    continue
                r, g, b = self.kind_color(intensity, (midi - low) / max(1, rows - 1))
                cr.set_source_rgba(r, g, b, 0.25 + 0.75 * intensity)
                cr.rectangle(x, row_y(midi) + 0.5, w + 0.5, max(1.0, row_h - 1))
                cr.fill()
            if i == len(columns) - 1 and now - t < 0.3:
                latest = notes

        # The keys sounding now light up.
        for midi, intensity in latest.items():
            if low <= midi <= high:
                r, g, b = self.kind_color(intensity, (midi - low) / max(1, rows - 1))
                cr.set_source_rgba(r, g, b, 0.5 + 0.5 * intensity)
                cr.rectangle(2, row_y(midi) + 0.5, keys_w - 2, max(1.0, row_h - 1))
                cr.fill()
                if self.show_labels and row_h > 9 and intensity > 0.6:
                    self.draw_text_label(cr, keys_w + 4, row_y(midi) + row_h - 1, NOTE_NAMES[midi % 12])
