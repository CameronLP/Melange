# kinds/boing.py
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

"""Boing Ball: a checkered ball bouncing in front of a grid, spinning as
it goes. Music makes it bounce higher and spin faster."""

import math

import cairo
from gi.repository import Gdk, GLib

from melange.aux_common import VU_GAIN, rms


# Facets: latitude bands (pole to pole) x longitude segments.
BOING_BANDS = 8
BOING_SEGMENTS = 16

# The spin axis leans this far from vertical (radians).
BOING_TILT = 0.30

# Seconds per bounce, and how far across the window the ball drifts per
# second (fraction of the free width) at Speed 1x.
BOING_BOUNCE_SECONDS = 1.3
BOING_DRIFT_PER_SECOND = 0.22

# Spin at Spin 1x (radians per second).
BOING_SPIN = 2.2

# Smooth style: each checker facet drawn as this many pieces per side,
# shaded one by one, inside a perfectly round outline.
BOING_SMOOTH_SUBDIVISIONS = 3

# Squash on Impact: at the floor the ball is this much flatter (and
# BOING_STRETCH wider); it eases out over this many radii of height.
BOING_SQUASH = 0.22
BOING_STRETCH = 0.16
BOING_SQUASH_REACH = 0.5

# Light from the upper left, toward the viewer (unit vector).
_LIGHT = (-0.45, 0.55, 0.70)
_LIGHT_LENGTH = math.sqrt(sum(c * c for c in _LIGHT))
BOING_LIGHT = tuple(c / _LIGHT_LENGTH for c in _LIGHT)


def _rgba(spec):
    color = Gdk.RGBA()
    color.parse(spec)
    return color


class BoingMixin:
    """Boing Ball. Mixed into AuxVisualizerWindow."""

    def init_boing_state(self):
        """Settings (saved, see kind_settings.boing_settings) and motion
        state. Called from __init__ for every kind, like the others."""

        self.boing_color_a = _rgba("#d81e1e")
        self.boing_color_b = _rgba("#f2f2f2")
        self.boing_size = 0.45
        self.boing_speed = 1.0
        self.boing_spin = 1.0
        self.boing_reactivity = 1.0
        self.boing_show_grid = True
        self.boing_grid_color = _rgba("#a040c8")
        self.boing_shadow = True
        # Options, all off by default (the original look and motion):
        # "classic" facets or "smooth" shading; a true gravity arc
        # instead of |sin|; flattening at the floor.
        self.boing_style = "classic"
        self.boing_gravity = False
        self.boing_squash = False

        # Motion: horizontal position as a fraction of the free width,
        # its direction, the bounce phase (0..1 per bounce) and the spin.
        self.boing_x = 0.25
        self.boing_direction = 1.0
        self.boing_phase = 0.0
        self.boing_angle = 0.0
        self.boing_level = 0.0
        self.boing_timer = None

    def start_boing_timer(self):

        self.stop_boing_timer()
        self.boing_timer = GLib.timeout_add(self.tick_interval_ms(), self.boing_tick)

    def stop_boing_timer(self):

        if getattr(self, "boing_timer", None):
            GLib.source_remove(self.boing_timer)
            self.boing_timer = None

    def boing_tick(self):

        if self.drawing_area.get_width() <= 0:
            return True

        dt = self.tick_interval_ms() / 1000.0

        # Loudness, VU-style: fast up, slow down.
        level = min(1.0, max(rms(self.left), rms(self.right)) * VU_GAIN)
        self.boing_level = max(level, self.boing_level * 0.92)
        boost = self.boing_level * self.boing_reactivity

        self.boing_phase = (self.boing_phase + dt * self.boing_speed / BOING_BOUNCE_SECONDS) % 1.0

        self.boing_x += self.boing_direction * dt * self.boing_speed * BOING_DRIFT_PER_SECOND
        if self.boing_x >= 1.0:
            self.boing_x, self.boing_direction = 1.0, -1.0
        elif self.boing_x <= 0.0:
            self.boing_x, self.boing_direction = 0.0, 1.0

        # Spins the way it rolls; music spins it faster.
        self.boing_angle += self.boing_direction * dt * BOING_SPIN * self.boing_spin * (1.0 + boost)
        self.boing_angle %= 2 * math.pi

        self.drawing_area.queue_draw()
        return True

    def boing_layout(self, width, height):
        """(cx, cy, radius, floor_y, squash_x, squash_y) for the ball this
        frame: its center, size, the floor line, and how much it's
        stretched across and flattened (1.0, 1.0 unless squashing)."""

        radius = max(4.0, min(width, height) * self.boing_size / 2)
        floor_y = height - max(8.0, height * 0.14)
        top_y = max(radius + 4.0, height * 0.08 + radius)
        lowest_y = floor_y - radius
        cx = radius + (width - 2 * radius) * self.boing_x

        # Bounce: |sin| makes the hard floor contact, or, with
        # Realistic Bounce, a gravity parabola (same period and height;
        # it leaves and meets the floor faster, 4 vs pi in height per
        # bounce, and spends longer near the top). Music raises the top of the arc
        # (from 55% of the room up to all of it).
        reach = min(1.0, 0.55 + 0.45 * self.boing_level * self.boing_reactivity)
        phase = self.boing_phase
        if self.boing_gravity:
            arc = 4.0 * phase * (1.0 - phase)
        else:
            arc = abs(math.sin(math.pi * phase))
        lift = arc * (lowest_y - top_y) * reach

        squash_x = squash_y = 1.0
        if self.boing_squash:
            # Flattest touching the floor, easing out as it rises; the
            # bottom stays on the floor.
            contact = max(0.0, 1.0 - lift / (radius * BOING_SQUASH_REACH))
            squash_y = 1.0 - BOING_SQUASH * contact
            squash_x = 1.0 + BOING_STRETCH * contact

        cy = lowest_y - lift + radius * (1.0 - squash_y)
        return cx, cy, radius, floor_y, squash_x, squash_y

    def draw_boing_grid(self, cr, width, height, floor_y):

        color = self.boing_grid_color
        cr.set_source_rgba(color.red, color.green, color.blue, 0.85)
        cr.set_line_width(max(1.0, min(width, height) / 240))

        # Wall: squares down to the floor line.
        step = max(12.0, min(width, height) / 10)
        x = (width % step) / 2
        while x <= width:
            cr.move_to(x, 0)
            cr.line_to(x, floor_y)
            x += step
        y = floor_y
        while y >= 0:
            cr.move_to(0, y)
            cr.line_to(width, y)
            y -= step
        cr.stroke()

        # Floor: lines toward a point far behind the wall, and a few
        # rows getting closer together with distance.
        depth = height - floor_y
        if depth > 2:
            vanish_x, vanish_y = width / 2, floor_y - height * 2
            x = (width % step) / 2 - step * 4
            while x <= width + step * 4:
                t = (floor_y - vanish_y) / (height - vanish_y)
                cr.move_to(vanish_x + (x - vanish_x) * t, floor_y)
                cr.line_to(x, height)
                x += step
            for row in range(1, 4):
                y = floor_y + depth * (row / 4) ** 1.6
                cr.move_to(0, y)
                cr.line_to(width, y)
            cr.stroke()

    def boing_facets(self, cx, cy, radius, squash_x=1.0, squash_y=1.0, pieces=1):
        """Visible facets, back to front: (depth, points, shade, color).
        `pieces` splits each checker facet into pieces x pieces, each
        shaded on its own (the Smooth style)."""

        cos_t, sin_t = math.cos(BOING_TILT), math.sin(BOING_TILT)
        lx, ly, lz = BOING_LIGHT
        facets = []

        def point(lat, lon):
            # On the unit sphere (y up, z toward the viewer), then the
            # spin axis tilted in the screen plane.
            x = math.cos(lat) * math.sin(lon)
            y = math.sin(lat)
            z = math.cos(lat) * math.cos(lon)
            return x * cos_t - y * sin_t, x * sin_t + y * cos_t, z

        bands, segments = BOING_BANDS * pieces, BOING_SEGMENTS * pieces
        rx, ry = radius * squash_x, radius * squash_y
        for band in range(bands):
            lat0 = -math.pi / 2 + math.pi * band / bands
            lat1 = lat0 + math.pi / bands
            for segment in range(segments):
                lon0 = self.boing_angle + 2 * math.pi * segment / segments
                lon1 = lon0 + 2 * math.pi / segments
                corners = [point(lat0, lon0), point(lat0, lon1), point(lat1, lon1), point(lat1, lon0)]
                nx, ny, nz = point((lat0 + lat1) / 2, (lon0 + lon1) / 2)
                if nz <= -0.02:
                    continue  # facing away
                shade = 0.45 + 0.55 * max(0.0, nx * lx + ny * ly + nz * lz)
                checker = band // pieces + segment // pieces
                color = self.boing_color_a if checker % 2 == 0 else self.boing_color_b
                points = [(cx + px * rx, cy - py * ry) for px, py, _ in corners]
                facets.append((nz, points, shade, color))

        facets.sort(key=lambda facet: facet[0])
        return facets

    def draw_boing(self, cr, width, height):

        self.paint_background(cr)

        if width <= 0 or height <= 0:
            return

        cx, cy, radius, floor_y, squash_x, squash_y = self.boing_layout(width, height)
        smooth = self.boing_style == "smooth"

        if self.boing_show_grid:
            self.draw_boing_grid(cr, width, height, floor_y)

        if self.boing_shadow:
            cr.set_source_rgba(0, 0, 0, 0.45)
            self.boing_ellipse(cr, cx + radius * 0.35, cy + radius * 0.12, radius * squash_x, radius * squash_y)
            cr.fill()

        pieces = BOING_SMOOTH_SUBDIVISIONS if smooth else 1
        facets = self.boing_facets(cx, cy, radius, squash_x, squash_y, pieces)

        if smooth:
            # A perfectly round outline: everything inside the ellipse,
            # over a dark base so no background shows at the edge.
            cr.save()
            self.boing_ellipse(cr, cx, cy, radius * squash_x, radius * squash_y)
            cr.clip()
            cr.set_source_rgb(0.12, 0.04, 0.04)
            cr.paint()

        cr.set_line_join(1)  # cairo.LINE_JOIN_ROUND: no hairline gaps
        cr.set_line_width(0.6)
        for _, points, shade, color in facets:
            cr.move_to(*points[0])
            for x, y in points[1:]:
                cr.line_to(x, y)
            cr.close_path()
            cr.set_source_rgb(color.red * shade, color.green * shade, color.blue * shade)
            cr.fill_preserve()
            cr.stroke()

        if smooth:
            self.draw_boing_gloss(cr, cx, cy, radius * squash_x, radius * squash_y)
            cr.restore()

    @staticmethod
    def boing_ellipse(cr, cx, cy, rx, ry):

        cr.save()
        cr.translate(cx, cy)
        cr.scale(max(rx, 0.1), max(ry, 0.1))
        cr.new_sub_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()

    def draw_boing_gloss(self, cr, cx, cy, rx, ry):
        """Smooth style: a soft highlight toward the light and a darker
        rim, so the ball reads as round and glossy."""

        r = max(rx, ry)
        hx, hy = cx - rx * 0.38, cy - ry * 0.42
        highlight = cairo.RadialGradient(hx, hy, 0, hx, hy, r * 0.75)
        highlight.add_color_stop_rgba(0.0, 1, 1, 1, 0.55)
        highlight.add_color_stop_rgba(0.25, 1, 1, 1, 0.18)
        highlight.add_color_stop_rgba(1.0, 1, 1, 1, 0.0)
        cr.set_source(highlight)
        cr.paint()

        rim = cairo.RadialGradient(cx, cy, r * 0.55, cx, cy, r)
        rim.add_color_stop_rgba(0.0, 0, 0, 0, 0.0)
        rim.add_color_stop_rgba(1.0, 0, 0, 0, 0.35)
        cr.set_source(rim)
        cr.paint()
