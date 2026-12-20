# kinds/animated.py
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


"""Shared plumbing for the kinds added after the Fun group went: the
animation timer (ANIMATED_AUX_KINDS), whether audio is still arriving,
and per-kind hooks the window calls by name:

    init_<kind>_state()   once, from __init__, for every window
    <kind>_hear(l, r, m)  every audio chunk, before the frame-rate cap
    <kind>_reset()        Reset All: back to an empty picture
    <kind>_active()       animated kinds: whether a frame is worth drawing
"""

import time

import cairo

from gi.repository import GLib

from melange.aux_common import ANIMATED_AUX_KINDS

# After this long without a chunk (paused, or the silence gate holding
# audio back) the animated kinds treat the input as silent, so they
# settle instead of acting on the last chunk forever.
STALE_AUDIO_SECONDS = 0.25


class AnimationMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_animation_state(self):

        self.anim_timer = None
        self.last_audio_time = 0.0

    def tick_interval_ms(self):

        fps = self.frame_rate_cap or 60

        return max(16, int(1000 / fps))

    def start_animation(self):

        self.stop_animation()
        if self.kind in ANIMATED_AUX_KINDS:
            self.anim_timer = GLib.timeout_add(self.tick_interval_ms(), self.animation_tick)

    def stop_animation(self):

        if self.anim_timer:
            GLib.source_remove(self.anim_timer)
            self.anim_timer = None

    def animation_tick(self):

        active = getattr(self, f"{self.kind}_active", None)
        if active is None or active():
            self.queue_frame()
        return GLib.SOURCE_CONTINUE

    def audio_is_fresh(self):

        return time.monotonic() - self.last_audio_time < STALE_AUDIO_SECONDS

    def hear_audio(self, left, right, mono):
        """Per chunk, ahead of the frame-rate cap (push_audio)."""

        self.last_audio_time = time.monotonic()
        hear = getattr(self, f"{self.kind}_hear", None)
        if hear is not None:
            hear(left, right, mono)

    def reset_kind_runtime(self):

        reset = getattr(self, f"{self.kind}_reset", None)
        if reset is not None:
            reset()

    def fresh_magnitudes(self):
        """The current spectrum, or None while no audio is arriving."""

        if not self.audio_is_fresh() or len(self.spectrum_buffer) < self.spectrum_buffer.maxlen:
            return None
        return self.current_magnitudes()

    def kind_color(self, level, position, zones=(0.6, 0.85)):
        """(r, g, b) for one element of these kinds, by Color Style:
        Classic colors by how loud it is (green, yellow, red), Solid is
        the Color, Gradient runs the palette by `position` (0..1 along
        the element's own axis: frequency, depth, time...). Match and
        Reverse Colors apply as everywhere (effective_colors)."""

        mode = self.color_mode
        if mode == "classic":
            return self.meter_color(min(1.0, level), zones)
        if mode == "solid":
            return (self.color.red, self.color.green, self.color.blue)
        return self.mode_color(min(1.0, max(0.0, position)))

    def fill_with_background(self, cr):
        """Fill the current path with the background - cleared when it's
        transparent - to hide what's behind it (Audio Terrain's ridges)."""

        rgb = self.background_rgb()
        if rgb is None:
            cr.save()
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.set_source_rgba(0, 0, 0, 0)
            cr.fill()
            cr.restore()
        else:
            cr.set_source_rgb(*rgb)
            cr.fill()

    @staticmethod
    def frame_dt(last, now, limit=0.1):
        """Seconds since `last`, capped so a stall doesn't jump."""

        return min(limit, max(0.0, now - last)) if last else 1 / 60
