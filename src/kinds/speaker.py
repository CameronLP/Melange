# kinds/speaker.py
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


"""Speaker: a woofer whose cone pumps with the bass, and a tweeter that
shimmers with the treble. Driven by the bass *level* itself every frame
(not detected beats), through a stiff spring so the cone moves smoothly
between audio chunks (ANIMATED_AUX_KINDS)."""

import math
import time

import cairo

from melange.aux_common import band_level

SPEAKER_BASS = (30.0, 150.0)
SPEAKER_TREBLE = (4000.0, 14000.0)
SPEAKER_SPRING_HZ = 9.0
SPEAKER_DAMPING = 0.55


class SpeakerMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_speaker_state(self):

        self.speaker_excursion = 1.0
        self.speaker_tweeter = True
        self.speaker_glow = True
        self.speaker_bass = 0.0
        self.speaker_treble = 0.0
        self.speaker_cone = 0.0
        self.speaker_velocity = 0.0
        self.speaker_last_time = 0.0

        if self.kind == "speaker":
            self.color_style = "classic"
            self.decay = 0.8

    def speaker_reset(self):

        self.speaker_bass = self.speaker_treble = 0.0
        self.speaker_cone = self.speaker_velocity = 0.0

    def speaker_active(self):

        return (
            self.audio_is_fresh()
            or abs(self.speaker_cone) > 0.002
            or abs(self.speaker_velocity) > 0.01
            or self.speaker_bass > 0.002
            or self.speaker_treble > 0.002
        )

    def speaker_step(self):

        now = time.monotonic()
        dt = self.frame_dt(self.speaker_last_time, now)
        self.speaker_last_time = now

        magnitudes = self.fresh_magnitudes()
        bass = band_level(magnitudes, *SPEAKER_BASS) if magnitudes else 0.0
        treble = band_level(magnitudes, *SPEAKER_TREBLE) if magnitudes else 0.0

        # Decay per 1/30 s, whatever the frame rate.
        fall = self.decay ** (dt * 30)
        self.speaker_bass = max(bass, self.speaker_bass * fall)
        self.speaker_treble = max(treble, self.speaker_treble * fall)

        # Cone: a damped spring pulled toward the bass level.
        target = self.speaker_bass ** 1.5
        stiffness = (2 * math.pi * SPEAKER_SPRING_HZ) ** 2
        damping = 2 * SPEAKER_DAMPING * math.sqrt(stiffness)
        steps = max(1, int(dt / 0.004))
        for _ in range(steps):
            pull = stiffness * (target - self.speaker_cone) - damping * self.speaker_velocity
            self.speaker_velocity += pull * dt / steps
            self.speaker_cone += self.speaker_velocity * dt / steps

    def draw_speaker(self, cr, width, height):

        self.paint_background(cr)
        self.speaker_step()

        tweeter = self.speaker_tweeter and height > 90
        if tweeter and height > width * 1.15:
            woofer_r = min(width / 2, height * 0.62 / 2) - 8
            woofer_c = (width / 2, height - 8 - woofer_r)
            tweeter_r = min(woofer_r * 0.4, (height - woofer_r * 2 - 24) / 2)
            tweeter_c = (width / 2, 8 + tweeter_r)
        elif tweeter:
            woofer_r = min(height / 2 - 8, width * 0.68 / 2)
            woofer_c = (8 + woofer_r + max(0, (width - woofer_r * 2.8 - 24) / 2), height / 2)
            tweeter_r = min(woofer_r * 0.4, (width - woofer_c[0] - woofer_r - 16) / 2)
            tweeter_c = (woofer_c[0] + woofer_r + 8 + tweeter_r, height / 2)
        else:
            woofer_r = min(width, height) / 2 - 8
            woofer_c = (width / 2, height / 2)
            tweeter_r = 0

        if woofer_r > 6:
            self.draw_driver(cr, *woofer_c, woofer_r, self.speaker_cone * self.speaker_excursion, self.speaker_bass)
        if tweeter and tweeter_r > 5:
            self.draw_driver(cr, *tweeter_c, tweeter_r, self.speaker_treble * 0.35 * self.speaker_excursion, self.speaker_treble, dome=True)

    def draw_driver(self, cr, cx, cy, radius, push, level, dome=False):
        """One driver: basket ring, rubber surround, cone and dust cap.
        `push` (0..~1.5) moves the cone out: larger, lit from the front."""

        glow_rgb = self.kind_color(level, level)

        # Glow ring behind the basket.
        if self.speaker_glow and level > 0.02:
            r, g, b = glow_rgb
            halo = cairo.RadialGradient(cx, cy, radius * 0.9, cx, cy, radius * 1.12)
            halo.add_color_stop_rgba(0, r, g, b, 0.55 * level)
            halo.add_color_stop_rgba(1, r, g, b, 0.0)
            cr.set_source(halo)
            cr.arc(cx, cy, radius * 1.12, 0, 2 * math.pi)
            cr.fill()

        # Basket / mounting ring with screws.
        cr.set_source_rgb(0.16, 0.16, 0.18)
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(0.32, 0.32, 0.35)
        for i in range(4 if dome else 6):
            a = math.pi / 4 + i * 2 * math.pi / (4 if dome else 6)
            cr.arc(cx + radius * 0.92 * math.cos(a), cy + radius * 0.92 * math.sin(a), max(1.0, radius * 0.03), 0, 2 * math.pi)
            cr.fill()

        surround_out = radius * 0.84
        swell = 1.0 + 0.06 * push
        surround_in = radius * 0.7 * swell

        # Rubber surround: a torus, lit from the top-left.
        roll = cairo.RadialGradient(cx - radius * 0.1, cy - radius * 0.1, surround_in, cx, cy, surround_out)
        roll.add_color_stop_rgb(0.0, 0.05, 0.05, 0.06)
        roll.add_color_stop_rgb(0.5, 0.2 + 0.1 * push, 0.2 + 0.1 * push, 0.22 + 0.1 * push)
        roll.add_color_stop_rgb(1.0, 0.04, 0.04, 0.05)
        cr.set_source(roll)
        cr.arc(cx, cy, surround_out, 0, 2 * math.pi)
        cr.fill()

        # Cone: tinted by the color, lighter as it pushes out.
        r, g, b = glow_rgb if self.color_mode != "classic" else (0.5, 0.5, 0.55)
        base = 0.22 + 0.25 * min(1.0, push)
        cone = cairo.RadialGradient(cx - surround_in * 0.25 * push, cy - surround_in * 0.25 * push, 0, cx, cy, surround_in)
        cone.add_color_stop_rgb(0.0, base + r * 0.35, base + g * 0.35, base + b * 0.35)
        cone.add_color_stop_rgb(1.0, 0.05 + r * 0.12, 0.05 + g * 0.12, 0.05 + b * 0.12)
        cr.set_source(cone)
        cr.arc(cx, cy, surround_in, 0, 2 * math.pi)
        cr.fill()

        if not dome:
            # Ribs: faint rings that spread as the cone moves.
            cr.set_line_width(1)
            for k in (0.45, 0.62, 0.8):
                cr.set_source_rgba(0, 0, 0, 0.18)
                cr.arc(cx, cy, surround_in * k * (1 + 0.04 * push), 0, 2 * math.pi)
                cr.stroke()

        # Dust cap / tweeter dome with a highlight.
        cap = surround_in * (0.85 if dome else 0.32) * (1 + 0.1 * push)
        light = 0.35 + 0.35 * min(1.0, push)
        dust = cairo.RadialGradient(cx - cap * 0.35, cy - cap * 0.4, cap * 0.05, cx, cy, cap)
        dust.add_color_stop_rgb(0.0, light + 0.3, light + 0.3, light + 0.32)
        dust.add_color_stop_rgb(1.0, 0.06 + r * 0.2, 0.06 + g * 0.2, 0.07 + b * 0.2)
        cr.set_source(dust)
        cr.arc(cx, cy, cap, 0, 2 * math.pi)
        cr.fill()
