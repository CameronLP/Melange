# kinds/chroma.py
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


"""Chromagram: how much of each of the 12 notes (C, C#, ... B, any
octave) is sounding, as a one-octave keyboard, 12 bars, or a circle of
fifths. Folds an 8192-point spectrum (5.4 Hz bins - the shared 2048-
point one is 21.5 Hz, wider than a semitone below ~360 Hz) onto pitch
classes. LONG_FFT_SIZE samples are kept by chroma_hear; the Tuner
shares the same buffer and transform."""

import math
from collections import deque

from melange.aux_common import SAMPLE_RATE, fft_magnitudes

LONG_FFT_SIZE = 8192
NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]
CHROMA_STYLE_CHOICES = [("keys", "Keyboard"), ("bars", "Bars"), ("wheel", "Circle of Fifths")]
# Which keys of one octave are black (pitch classes).
BLACK_KEYS = {1, 3, 6, 8, 10}


class ChromaMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_chroma_state(self):

        self.chroma_style = "keys"
        self.chroma_relative = True       # strongest note always full
        self.chroma_levels = [0.0] * 12
        self.chroma_map_key = None
        self.chroma_map = []
        self.long_buffer = deque(maxlen=LONG_FFT_SIZE)
        self.long_magnitudes = None       # cached per chunk
        self.long_magnitudes_fresh = False
        self.chroma_reference = 1e-6

        if self.kind == "chroma":
            self.color_style = "gradient"
            self.freq_min = 110.0
            self.freq_max = 4200.0
            self.decay = 0.8
            self.show_labels = True

    def chroma_hear(self, left, right, mono):

        self.long_buffer.extend(
            mono if mono is not None else [(l + r) / 2.0 for l, r in zip(left, right)]
        )
        self.long_magnitudes_fresh = False

    def chroma_reset(self):

        self.chroma_levels = [0.0] * 12
        self.long_buffer.clear()
        self.long_magnitudes = None
        self.chroma_reference = 1e-6

    def long_spectrum(self):
        """The 8192-point magnitudes of the latest audio (computed at
        most once per chunk), or None until the buffer has filled."""

        if len(self.long_buffer) < LONG_FFT_SIZE:
            return None
        if not self.long_magnitudes_fresh or self.long_magnitudes is None:
            self.long_magnitudes = fft_magnitudes(list(self.long_buffer))
            self.long_magnitudes_fresh = True
        return self.long_magnitudes

    def chroma_bin_map(self):
        """(bin, pitch class, weight) for every bin in the frequency
        range; weight falls off toward the edge between two notes."""

        key = (self.freq_min, self.freq_max)
        if key != self.chroma_map_key:
            bin_hz = SAMPLE_RATE / LONG_FFT_SIZE
            mapping = []
            lo = max(1, int(self.freq_min / bin_hz))
            hi = min(LONG_FFT_SIZE // 2 - 1, int(self.freq_max / bin_hz))
            for k in range(lo, hi + 1):
                midi = 69 + 12 * math.log2(k * bin_hz / 440.0)
                nearest = round(midi)
                weight = max(0.0, 1.0 - 2.0 * abs(midi - nearest))
                if weight > 0:
                    mapping.append((k, nearest % 12, weight))
            self.chroma_map, self.chroma_map_key = mapping, key
        return self.chroma_map

    def update_chroma_levels(self):

        magnitudes = self.long_spectrum()
        energy = [0.0] * 12
        if magnitudes is not None:
            for k, pitch_class, weight in self.chroma_bin_map():
                m = magnitudes[k]
                energy[pitch_class] += m * m * weight

        strongest = max(energy)
        # Relative: each frame's strongest note is full height, so the
        # picture is the same whatever the volume. Absolute: against a
        # slowly-falling reference, so quiet passages look quiet.
        if self.chroma_relative:
            reference = strongest
        else:
            self.chroma_reference = max(strongest, self.chroma_reference * 0.997, 1e-6)
            reference = self.chroma_reference

        # Below this the input is silence or hiss: let the notes fall.
        audible = strongest > (LONG_FFT_SIZE / 4) ** 2 * 1e-6
        for i in range(12):
            new = math.sqrt(energy[i] / reference) if audible and reference > 0 else 0.0
            # Sharpen: a chord's notes stand out from the leakage around them.
            new = new ** 2
            self.chroma_levels[i] = max(new, self.chroma_levels[i] * self.decay)

    def draw_chroma(self, cr, width, height):

        self.paint_background(cr)
        self.update_chroma_levels()

        if self.chroma_style == "bars":
            self.draw_chroma_bars(cr, width, height)
        elif self.chroma_style == "wheel":
            self.draw_chroma_wheel(cr, width, height)
        else:
            self.draw_chroma_keys(cr, width, height)

    def chroma_color(self, pitch_class, level, position=None):

        if position is None:
            position = pitch_class / 11
        return self.kind_color(level, position)

    def draw_chroma_bars(self, cr, width, height):

        margin = 8
        label_room = 14 if self.show_labels else 0
        area_h = height - margin * 2 - label_room
        gap = 3
        bar_w = (width - margin * 2 - gap * 11) / 12
        for i, level in enumerate(self.chroma_levels):
            x = margin + i * (bar_w + gap)
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.rectangle(x, margin, bar_w, area_h)
            cr.fill()
            filled = area_h * min(1.0, level)
            cr.set_source_rgb(*self.chroma_color(i, level))
            cr.rectangle(x, margin + area_h - filled, bar_w, filled)
            cr.fill()
            if self.show_labels:
                name = NOTE_NAMES[i]
                self.draw_text_label(cr, x + bar_w / 2 - self.label_width(cr, name) / 2, height - margin + 2, name)

    def draw_chroma_keys(self, cr, width, height):

        margin = 8
        whites = [0, 2, 4, 5, 7, 9, 11]
        key_w = (width - margin * 2) / 7
        key_h = height - margin * 2
        levels = self.chroma_levels

        def lit(base, i):
            level = min(1.0, levels[i])
            color = self.chroma_color(i, level)
            return tuple(b + (c - b) * level for b, c in zip(base, color))

        for slot, i in enumerate(whites):
            x = margin + slot * key_w
            cr.set_source_rgb(*lit((0.88, 0.88, 0.9), i))
            self.rounded_rect_path(cr, x + 1, margin, key_w - 2, key_h, 4)
            cr.fill()
            if self.show_labels:
                name = NOTE_NAMES[i]
                self.draw_text_label(cr, x + key_w / 2 - self.label_width(cr, name) / 2, margin + key_h - 6, name)

        black_w = key_w * 0.6
        black_h = key_h * 0.6
        # Black keys sit between these white-key slots.
        for after_slot, i in ((0, 1), (1, 3), (3, 6), (4, 8), (5, 10)):
            x = margin + (after_slot + 1) * key_w - black_w / 2
            cr.set_source_rgb(*lit((0.1, 0.1, 0.12), i))
            self.rounded_rect_path(cr, x, margin, black_w, black_h, 3)
            cr.fill()
            if self.show_labels and black_w > 18:
                name = NOTE_NAMES[i]
                self.draw_text_label(cr, x + black_w / 2 - self.label_width(cr, name) / 2, margin + black_h - 6, name)

    def draw_chroma_wheel(self, cr, width, height):

        cx, cy = width / 2, height / 2
        outer = max(10.0, min(width, height) / 2 - 8)
        inner = outer * 0.3
        step = 2 * math.pi / 12
        for slot in range(12):
            # Circle of fifths: C G D A E B F# C# G# D# A# F.
            i = (slot * 7) % 12
            level = min(1.0, self.chroma_levels[i])
            a = -math.pi / 2 + slot * step
            radius = inner + (outer - inner) * (0.15 + 0.85 * level)
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.arc(cx, cy, outer, a - step / 2 + 0.02, a + step / 2 - 0.02)
            cr.arc_negative(cx, cy, inner, a + step / 2 - 0.02, a - step / 2 + 0.02)
            cr.close_path()
            cr.fill()
            cr.set_source_rgb(*self.chroma_color(i, level, slot / 11))
            cr.arc(cx, cy, radius, a - step / 2 + 0.02, a + step / 2 - 0.02)
            cr.arc_negative(cx, cy, inner, a + step / 2 - 0.02, a - step / 2 + 0.02)
            cr.close_path()
            cr.fill()
            if self.show_labels:
                name = NOTE_NAMES[i]
                lx = cx + (inner * 0.62) * math.cos(a) - self.label_width(cr, name) / 2
                ly = cy + (inner * 0.62) * math.sin(a) + 4
                self.draw_text_label(cr, lx, ly, name)
