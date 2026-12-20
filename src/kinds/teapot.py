# kinds/teapot.py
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

"""Utah Teapot: Newell's teapot (kinds/teapot_data.py), turning slowly.
Drag to look at it from any side. Music spins it faster, and the lid
hops on the beat."""

from functools import lru_cache
import math
import random

import cairo
from gi.repository import Gdk, GLib

from melange.aux_common import VU_GAIN, BassOnsetDetector, rms
from melange.kinds.teapot_data import TEAPOT_PATCHES, TEAPOT_POINTS
from melange.mini_visualizer_base import MAIN_PALETTE_VERSION, VIEW_DEFAULTS


# Camera distance for the perspective, in teapot radii (the model is
# scaled to fit a unit sphere).
TEAPOT_CAMERA_DISTANCE = 4.0

# How high the lid hops on a full beat, in teapot radii.
TEAPOT_LID_HOP = 0.3

# Reactions, at Audio Reactivity 1x:
# Wobble: rocks on its base to the beat - each beat tips it this many
# degrees to the other side, through a quick spring (TEAPOT_ROCK_HZ,
# TEAPOT_ROCK_DAMPING) so the tip lands about 0.1 s after the beat;
# without beats the lean fades over TEAPOT_ROCK_SETTLE seconds.
TEAPOT_WOBBLE_DEGREES = 9.0
TEAPOT_ROCK_HZ = 4.0
TEAPOT_ROCK_DAMPING = 0.7
TEAPOT_ROCK_SETTLE = 0.6
# Pulse: a beat swells it by this much, gone in about a quarter second.
TEAPOT_PULSE = 0.09
# Glow: heats toward this color as the music stays loud (about a
# second to warm up, a few to cool down).
TEAPOT_HOT = (1.0, 0.32, 0.08)
# Steam: puffs per second at full heat and how long one lasts
# (seconds). Steady steam keeps below TEAPOT_STEAM_STEADY_MAX puffs so
# a beat's chuff always has room up to TEAPOT_STEAM_MAX.
TEAPOT_STEAM_RATE = 8.0
TEAPOT_STEAM_LIFE = 1.6
TEAPOT_STEAM_STEADY_MAX = 50
TEAPOT_STEAM_MAX = 75
# A beat's chuff: this many puffs (at Audio Reactivity 1x), shot out of
# the spout fast and slowing down, bigger and brighter than the steady
# steam, which thins for a moment after it.
TEAPOT_CHUFF_PUFFS = 6
TEAPOT_CHUFF_LIFE = 1.2

# Lid: on a beat it's up at once, at this height (times
# TEAPOT_LID_HOP, scaled by Audio Reactivity) - the top of the hop is
# what reads as "the beat", so it lands on it rather than a rise later -
# then falls back under TEAPOT_LID_GRAVITY, down in about 0.24 s.
TEAPOT_LID_HEIGHT = 0.47
TEAPOT_LID_GRAVITY = 16.0

# Light from the upper left, toward the viewer, in view space.
_LIGHT = (-0.5, 0.6, 0.65)
_LIGHT_LENGTH = math.sqrt(sum(c * c for c in _LIGHT))
TEAPOT_LIGHT = tuple(c / _LIGHT_LENGTH for c in _LIGHT)
_HALF = (TEAPOT_LIGHT[0], TEAPOT_LIGHT[1], TEAPOT_LIGHT[2] + 1.0)
_HALF_LENGTH = math.sqrt(sum(c * c for c in _HALF))
TEAPOT_HALF_VECTOR = tuple(c / _HALF_LENGTH for c in _HALF)


def _bernstein(t):
    s = 1.0 - t
    return (s * s * s, 3 * t * s * s, 3 * t * t * s, t * t * t)


def _bernstein_derivative(t):
    s = 1.0 - t
    return (-3 * s * s, 3 * s * s - 6 * t * s, 6 * t * s - 3 * t * t, 3 * t * t)


def _evaluate(points, u, v):
    """Point and outward normal (unnormalized) of a 4x4 Bezier patch."""

    bu, bv = _bernstein(u), _bernstein(v)
    du, dv = _bernstein_derivative(u), _bernstein_derivative(v)
    p = [0.0, 0.0, 0.0]
    pu = [0.0, 0.0, 0.0]
    pv = [0.0, 0.0, 0.0]
    for i in range(4):
        for j in range(4):
            c = points[i * 4 + j]
            w, wu, wv = bu[i] * bv[j], du[i] * bv[j], bu[i] * dv[j]
            for k in range(3):
                p[k] += w * c[k]
                pu[k] += wu * c[k]
                pv[k] += wv * c[k]
    # cross(dP/dv, dP/du) points out of the surface in this data.
    n = (pv[1] * pu[2] - pv[2] * pu[1], pv[2] * pu[0] - pv[0] * pu[2], pv[0] * pu[1] - pv[1] * pu[0])
    return p, n


def _patches():
    """All 32 patches as (part, 16 points, mirrored)."""

    for part, indices in TEAPOT_PATCHES:
        points = [TEAPOT_POINTS[i] for i in indices]
        if part in ("handle", "spout"):
            yield part, points, False
            yield part, [(x, -y, z) for x, y, z in points], True
        else:
            # Quarter turns about z keep the winding.
            for quarter in range(4):
                c, s = (1, 0, -1, 0)[quarter], (0, 1, 0, -1)[quarter]
                yield part, [(x * c - y * s, x * s + y * c, z) for x, y, z in points], False


@lru_cache(maxsize=1)
def _body_profile():
    """The body's radius by height, (z, r) from the top down: the edge
    of its two patches that lies in the y=0 plane."""

    profile = []
    for part, indices in TEAPOT_PATCHES:
        if part != "body":
            continue
        points = [TEAPOT_POINTS[i] for i in indices]
        for step in range(41):
            p, _ = _evaluate(points, step / 40, 0.0)
            profile.append((p[2], math.hypot(p[0], p[1])))
    return sorted(profile, reverse=True)


def _body_radius(z):
    """The body's radius at height z, or None above or below it."""

    profile = _body_profile()
    for (z0, r0), (z1, r1) in zip(profile, profile[1:]):
        if z1 <= z <= z0:
            return r0 if z0 == z1 else r1 + (r0 - r1) * (z - z1) / (z0 - z1)
    return None


def _onto_body(p):
    """p, or, if it's inside the body, p pushed straight out from the
    axis onto the body's surface; and whether it was inside."""

    x, y, z = p
    r = _body_radius(z)
    distance = math.hypot(x, y)
    if r is None or distance >= r or distance == 0:
        return p, False
    return (x * r / distance, y * r / distance, z), True


@lru_cache(maxsize=4)
def teapot_mesh(detail):
    """The teapot as quads, scaled to fit a unit sphere centered on the
    origin, z up: (vertices, normals, quads, lid_flags, opening) where
    each quad is four vertex indices, lid_flags marks lid vertices, and
    opening is the rim's inner circle (z, radius) for the dark disc that
    stands in for the inside of the pot."""

    vertices, normals, quads, lid = [], [], [], []
    steps = [i / detail for i in range(detail + 1)]

    for part, points, mirrored in _patches():
        base = len(vertices)
        buried = []
        for u in steps:
            for v in steps:
                p, n = _evaluate(points, u, v)
                if n[0] * n[0] + n[1] * n[1] + n[2] * n[2] < 0.05 ** 2:
                    # A pole (lid knob, bottom center): the row's points
                    # all (or, in the lid's data, almost) meet, and the
                    # normal there is zero or points the wrong way. Take
                    # it from just off the pole.
                    _, n = _evaluate(points, min(max(u, 0.01), 0.99), v)
                if mirrored:
                    n = (-n[0], -n[1], -n[2])
                length = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1.0
                # The spout and handle start inside the body. With no
                # depth buffer, that hidden part would be drawn over the
                # body where they join, so they end at its surface.
                inside = False
                if part in ("spout", "handle"):
                    p, inside = _onto_body(p)
                buried.append(inside)
                vertices.append(p)
                normals.append((n[0] / length, n[1] / length, n[2] / length))
                lid.append(part == "lid")
        row = detail + 1
        for i in range(detail):
            for j in range(detail):
                a = base + i * row + j
                quad = (a, a + 1, a + row + 1, a + row)
                # Wholly inside: flattened onto the body; drop it.
                if all(buried[k - base] for k in quad):
                    continue
                quads.append(quad)

    xs = [p[0] for p in vertices]
    ys = [p[1] for p in vertices]
    zs = [p[2] for p in vertices]
    center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2)
    radius = max(
        math.sqrt((x - center[0]) ** 2 + (y - center[1]) ** 2 + (z - center[2]) ** 2)
        for x, y, z in vertices
    )
    vertices = [
        ((x - center[0]) / radius, (y - center[1]) / radius, (z - center[2]) / radius)
        for x, y, z in vertices
    ]
    # The rim's inner edge: radius 1.4 at z 2.4 in the original units.
    opening = ((2.4 - center[2]) / radius, 1.4 / radius, (-center[0] / radius, -center[1] / radius))
    # Where steam comes out (the spout's lip), and the bottom it rocks on.
    landmarks = {
        "spout": ((3.3 - center[0]) / radius, -center[1] / radius, (2.5 - center[2]) / radius),
        "bottom": (-center[0] / radius, -center[1] / radius, min(p[2] for p in vertices)),
    }
    return tuple(vertices), tuple(normals), tuple(quads), tuple(lid), opening, landmarks


def _rgba(spec):
    color = Gdk.RGBA()
    color.parse(spec)
    return color


class TeapotMixin:
    """Utah Teapot. Mixed into AuxVisualizerWindow."""

    def init_teapot_state(self):
        """Settings (saved, see kind_settings.teapot_settings), the
        camera (saved, hidden: changed by dragging) and motion state."""

        self.teapot_color = _rgba("#cfd8e8")
        self.teapot_style = "smooth"
        self.teapot_glossy = True
        self.teapot_detail = 6
        self.teapot_spin_speed = 25.0
        self.teapot_reactivity = 1.0
        self.teapot_lid_hop = True
        self.teapot_steam = True
        self.teapot_glow = True
        self.teapot_wobble = True
        self.teapot_pulse = True
        self.teapot_beat_sensitivity = 1.4

        azimuth, elevation = VIEW_DEFAULTS["teapot"]
        self.teapot_azimuth = math.radians(azimuth)
        self.teapot_elevation = math.radians(elevation)
        self.teapot_zoom = 1.0
        self.teapot_pan_x = 0.0
        self.teapot_pan_y = 0.0
        self.teapot_rotate_start = (self.teapot_azimuth, self.teapot_elevation)

        self.teapot_spin = 0.0
        self.teapot_level = 0.0
        self.teapot_lid = 0.0
        self.teapot_lid_velocity = 0.0
        self.teapot_beats = BassOnsetDetector()
        self.teapot_beat_pending = False
        self.teapot_timer = None
        self.teapot_drawn_palette = None
        # Reaction state: heat (0..1, slow), wobble size and phase, the
        # beat pulse (1 on a beat, decaying), and steam puffs in world
        # space: [x, y, z, vx, vy, vz, age].
        self.teapot_heat = 0.0
        self.teapot_rock_angle = 0.0      # degrees, + tips the spout down
        self.teapot_rock_velocity = 0.0
        self.teapot_rock_target = 0.0
        self.teapot_rock_side = 1.0
        self.teapot_pulse_level = 0.0
        self.teapot_puffs = []
        self.teapot_steam_due = 0.0
        self.teapot_chuff_hush = 0.0

    # --- motion ---------------------------------------------------------

    def start_teapot_timer(self):

        self.stop_teapot_timer()
        self.teapot_timer = GLib.timeout_add(self.tick_interval_ms(), self.teapot_tick)

    def stop_teapot_timer(self):

        if getattr(self, "teapot_timer", None):
            GLib.source_remove(self.teapot_timer)
            self.teapot_timer = None

    def teapot_tick(self):

        dt = self.tick_interval_ms() / 1000.0

        raw = max(rms(self.left), rms(self.right)) * VU_GAIN
        self.teapot_level = max(min(raw, 1.0), self.teapot_level * 0.92)
        boost = self.teapot_level * self.teapot_reactivity

        moved = False
        speed = self.teapot_spin_speed * (1.0 + 1.5 * boost)
        if speed:
            self.teapot_spin = (self.teapot_spin + math.radians(speed) * dt) % (2 * math.pi)
            moved = True

        reactivity = self.teapot_reactivity
        beat, self.teapot_beat_pending = self.teapot_beat_pending and reactivity > 0, False

        # Lid: a beat puts it straight up, even on its way back down;
        # it drops back fast so it's ready for the next one.
        if beat and self.teapot_lid_hop:
            self.teapot_lid = max(self.teapot_lid, TEAPOT_LID_HEIGHT * min(1.5, reactivity))
            self.teapot_lid_velocity = 0.0
            moved = True
        elif self.teapot_lid > 0.0:
            self.teapot_lid_velocity -= TEAPOT_LID_GRAVITY * dt
            self.teapot_lid = max(0.0, self.teapot_lid + self.teapot_lid_velocity * dt)
            if self.teapot_lid == 0.0:
                self.teapot_lid_velocity = 0.0
            moved = True

        # Pulse: swells on a beat.
        if beat and self.teapot_pulse:
            self.teapot_pulse_level = 1.0
        if self.teapot_pulse_level > 0.0:
            self.teapot_pulse_level = self.teapot_pulse_level * 0.82 if self.teapot_pulse_level > 0.01 else 0.0
            moved = True

        # Heat: warms up with sustained loudness, cools slowly.
        target = min(1.0, self.teapot_level * reactivity) if (self.teapot_glow or self.teapot_steam) else 0.0
        rate = 1.0 if target > self.teapot_heat else 0.3
        heat = self.teapot_heat + (target - self.teapot_heat) * min(1.0, rate * dt)
        self.teapot_heat = heat if heat > 0.002 else 0.0
        if self.teapot_glow and self.teapot_heat > 0.0:
            moved = True

        # Wobble: each beat tips it to the other side; a spring swings
        # it there; with no beats it settles upright.
        if self.teapot_wobble:
            if beat:
                self.teapot_rock_side = -self.teapot_rock_side
                self.teapot_rock_target = self.teapot_rock_side * TEAPOT_WOBBLE_DEGREES * min(1.5, reactivity)
            else:
                self.teapot_rock_target *= math.exp(-dt / TEAPOT_ROCK_SETTLE)
                if abs(self.teapot_rock_target) < 0.05:
                    self.teapot_rock_target = 0.0
            stiffness = (2 * math.pi * TEAPOT_ROCK_HZ) ** 2
            damping = 2 * TEAPOT_ROCK_DAMPING * math.sqrt(stiffness)
            # Small substeps: the spring is stiff for a 1/30 s frame.
            steps = max(1, int(dt / 0.004))
            for _ in range(steps):
                pull = stiffness * (self.teapot_rock_target - self.teapot_rock_angle) - damping * self.teapot_rock_velocity
                self.teapot_rock_velocity += pull * dt / steps
                self.teapot_rock_angle += self.teapot_rock_velocity * dt / steps
        else:
            self.teapot_rock_target = 0.0
            self.teapot_rock_velocity = 0.0
            self.teapot_rock_angle = 0.0
        if abs(self.teapot_rock_angle) > 0.05 or abs(self.teapot_rock_velocity) > 0.5:
            moved = True
        elif self.teapot_rock_angle and not self.teapot_rock_target:
            self.teapot_rock_angle = self.teapot_rock_velocity = 0.0
            moved = True

        if self.teapot_step_steam(dt, beat):
            moved = True

        # Matching the main visualizer: its color moved.
        if self.color_sync > 0 and self.teapot_drawn_palette != MAIN_PALETTE_VERSION[0]:
            self.teapot_drawn_palette = MAIN_PALETTE_VERSION[0]
            moved = True

        # Nothing changes while it stands still: don't redraw.
        if moved:
            self.drawing_area.queue_draw()
        return True

    def teapot_hear(self, left, right):
        """Each audio chunk (push_audio): a beat for the next tick?"""

        if self.teapot_beats.push(left, right, self.teapot_beat_sensitivity):
            self.teapot_beat_pending = True

    def teapot_step_steam(self, dt, beat):
        """Move the puffs, and let out new ones: steadily with heat, and
        a chuff on each beat. Whether there's any steam to draw.

        A puff is [x, y, z, vx, vy, vz, age, life, size, alpha, drag,
        fades_in] in world space."""

        puffs = self.teapot_puffs
        for puff in puffs:
            puff[0] += puff[3] * dt
            puff[1] += puff[4] * dt
            puff[2] += puff[5] * dt
            puff[3] *= puff[10]
            puff[4] *= puff[10]
            puff[6] += dt
        puffs[:] = [puff for puff in puffs if puff[6] < puff[7]]

        if not self.teapot_steam:
            puffs.clear()
            self.teapot_steam_due = 0.0
            self.teapot_chuff_hush = 0.0
            return False

        # Steady steam, thinner for a moment after a chuff.
        self.teapot_chuff_hush *= 0.9
        rate = TEAPOT_STEAM_RATE * self.teapot_heat ** 1.5 * (1.0 - 0.7 * self.teapot_chuff_hush)
        self.teapot_steam_due += rate * dt
        steady = int(self.teapot_steam_due)
        self.teapot_steam_due -= steady
        steady = min(steady, max(0, TEAPOT_STEAM_STEADY_MAX - len(puffs)))
        chuff = 0
        if beat:
            chuff = min(
                max(2, round(TEAPOT_CHUFF_PUFFS * min(1.5, self.teapot_reactivity))),
                TEAPOT_STEAM_MAX - len(puffs) - steady,
            )
            self.teapot_chuff_hush = 1.0

        if steady or chuff:
            # The spout turns with the teapot; puffs, once out, don't.
            x, y, z = teapot_mesh(int(self.teapot_detail))[5]["spout"]
            c, s = math.cos(self.teapot_spin), math.sin(self.teapot_spin)
            x, y = x * c - y * s, x * s + y * c
            out_x, out_y = c, s  # the spout points along +x before spinning
            for _ in range(steady):
                speed = random.uniform(0.15, 0.35)
                puffs.append([
                    x, y, z,
                    out_x * speed + random.uniform(-0.08, 0.08),
                    out_y * speed + random.uniform(-0.08, 0.08),
                    random.uniform(0.35, 0.6),
                    0.0, TEAPOT_STEAM_LIFE, 1.0, 0.55, 0.97, True,
                ])
            for k in range(chuff):
                # Fast out of the spout, the first puffs fastest, then
                # strong drag: a chuff, not a stream.
                speed = random.uniform(1.0, 1.4) * (1.0 - 0.06 * k)
                puffs.append([
                    x, y, z,
                    out_x * speed + random.uniform(-0.12, 0.12),
                    out_y * speed + random.uniform(-0.12, 0.12),
                    random.uniform(0.3, 0.55),
                    # No fade-in: at full strength on the beat itself.
                    0.0, TEAPOT_CHUFF_LIFE, random.uniform(1.6, 2.0), 0.85, 0.88, False,
                ])
        return bool(puffs)

    # --- view -----------------------------------------------------------

    def on_teapot_drag_begin(self, gesture, start_x, start_y):

        self.teapot_rotate_start = (self.teapot_azimuth, self.teapot_elevation)
        self.on_view_drag_begin(gesture)

    def on_teapot_drag_update(self, gesture, offset_x, offset_y):

        if self.view_panning:
            self.pan_drag(offset_x, offset_y)
            return

        start_azimuth, start_elevation = self.teapot_rotate_start
        self.teapot_azimuth = start_azimuth - math.radians(offset_x * 0.3)
        self.teapot_elevation = max(
            math.radians(-10), min(math.radians(85), start_elevation - math.radians(offset_y * 0.3))
        )
        self.drawing_area.queue_draw()

    def teapot_projection(self, width, height):
        """(rotate, to_screen) for this frame: rotate maps a model point
        or direction to view space (x right, y up, z toward the viewer);
        to_screen maps a view-space point to (screen x, screen y)."""

        angle = self.teapot_azimuth + self.teapot_spin
        ca, sa = math.cos(angle), math.sin(angle)
        ce, se = math.cos(self.teapot_elevation), math.sin(self.teapot_elevation)
        scale = min(width, height) * 0.42 * self.teapot_zoom
        scale *= 1.0 + TEAPOT_PULSE * self.teapot_pulse_level * min(1.5, self.teapot_reactivity)

        # Wobble: rocks spout-down/spout-up and a little side to side,
        # pivoting on its bottom.
        rock = math.radians(self.teapot_rock_angle)
        sway = rock * 0.3
        amount = abs(rock)
        cr_, sr_ = math.cos(rock), math.sin(rock)
        cs_, ss_ = math.cos(sway), math.sin(sway)
        _, _, _, _, _, landmarks = teapot_mesh(int(self.teapot_detail))
        px, py, pz = landmarks["bottom"]
        wobbling = amount > 1e-4

        def tilt(x, y, z, about_pivot):
            if not wobbling:
                return x, y, z
            if about_pivot:
                x, y, z = x - px, y - py, z - pz
            # About y (rock), then about x (sway).
            x, z = x * cr_ + z * sr_, -x * sr_ + z * cr_
            y, z = y * cs_ - z * ss_, y * ss_ + z * cs_
            if about_pivot:
                x, y, z = x + px, y + py, z + pz
            return x, y, z
        cx = width / 2 + self.teapot_pan_x * width
        cy = height / 2 + self.teapot_pan_y * height
        distance = TEAPOT_CAMERA_DISTANCE

        def rotate(x, y, z, normal=False):
            x, y, z = tilt(x, y, z, not normal)
            x1 = x * ca - y * sa
            y1 = x * sa + y * ca
            # Screen right x1, up z, toward the viewer -y1; then the
            # camera tilts down by the elevation.
            return x1, z * ce + y1 * se, -y1 * ce + z * se

        def to_screen(vx, vy, vz):
            f = distance / (distance - vz)
            return cx + vx * f * scale, cy - vy * f * scale

        def world(x, y, z):
            # Steam: the camera only, no spin or wobble.
            x1 = x * math.cos(self.teapot_azimuth) - y * math.sin(self.teapot_azimuth)
            y1 = x * math.sin(self.teapot_azimuth) + y * math.cos(self.teapot_azimuth)
            return x1, z * ce + y1 * se, -y1 * ce + z * se

        self.teapot_world_to_view = world
        return rotate, to_screen

    def teapot_view_points(self, vertices, lid_flags, rotate):
        """Every vertex in view space, the lid lifted by its hop."""

        lift = self.teapot_lid * TEAPOT_LID_HOP
        return [
            rotate(x, y, z + lift) if is_lid else rotate(x, y, z)
            for (x, y, z), is_lid in zip(vertices, lid_flags)
        ]

    # --- drawing --------------------------------------------------------

    def teapot_items(self, width, height):
        """What to draw, back to front: (depth, points, colors), one
        color per point (Smooth) or one for the whole quad (Flat)."""

        vertices, normals, quads, lid_flags, opening, _ = teapot_mesh(int(self.teapot_detail))
        rotate, to_screen = self.teapot_projection(width, height)
        view = self.teapot_view_points(vertices, lid_flags, rotate)
        screen = [to_screen(*v) for v in view]
        view_normals = [rotate(*n, normal=True) for n in normals]

        base = self.teapot_base_color()
        glow = self.teapot_glow_amount()
        # Glowing: some light of its own, in the hot color.
        emit = tuple(h * glow * 0.45 for h in TEAPOT_HOT)
        lx, ly, lz = TEAPOT_LIGHT
        hx, hy, hz = TEAPOT_HALF_VECTOR
        glossy = self.teapot_glossy

        def shade(n):
            diffuse = max(0.0, n[0] * lx + n[1] * ly + n[2] * lz)
            light = 0.24 + 0.76 * diffuse
            highlight = 0.0
            if glossy:
                highlight = max(0.0, n[0] * hx + n[1] * hy + n[2] * hz) ** 48 * 0.7
            return tuple(min(1.0, c * light + e + highlight) for c, e in zip(base, emit))

        smooth = self.teapot_style == "smooth"
        vertex_colors = [shade(n) for n in view_normals] if smooth else None
        distance = TEAPOT_CAMERA_DISTANCE
        items = []

        for quad in quads:
            a, b, c, d = quad
            na, nb, nc, nd = view_normals[a], view_normals[b], view_normals[c], view_normals[d]
            nx = na[0] + nb[0] + nc[0] + nd[0]
            ny = na[1] + nb[1] + nc[1] + nd[1]
            nz = na[2] + nb[2] + nc[2] + nd[2]
            va, vb, vc, vd = view[a], view[b], view[c], view[d]
            mx = (va[0] + vb[0] + vc[0] + vd[0]) / 4
            my = (va[1] + vb[1] + vc[1] + vd[1]) / 4
            mz = (va[2] + vb[2] + vc[2] + vd[2]) / 4
            # Back face: the normal points away from the camera, which
            # sits at (0, 0, distance) in view space.
            if nx * -mx + ny * -my + nz * (distance - mz) <= 0:
                continue
            points = [screen[a], screen[b], screen[c], screen[d]]
            if smooth:
                colors = [vertex_colors[a], vertex_colors[b], vertex_colors[c], vertex_colors[d]]
            else:
                length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
                colors = shade((nx / length, ny / length, nz / length))
            items.append((mz, points, colors))

        # The inside of the pot: a dark disc across the rim's opening
        # (seen through the gap round the lid, and when it hops). It's
        # inside the pot, so whatever overlaps it on screen is in front
        # of it: draw it first.
        z, r, (ox, oy) = opening
        rim = [rotate(ox + r * math.cos(t), oy + r * math.sin(t), z)
               for t in (2 * math.pi * k / 32 for k in range(32))]
        center = rotate(ox, oy, z)
        center_xy = to_screen(*center)
        inside = (base[0] * 0.12, base[1] * 0.12, base[2] * 0.12)
        for k in range(32):
            p, q = rim[k], rim[(k + 1) % 32]
            points = [center_xy, center_xy, to_screen(*p), to_screen(*q)]
            colors = [inside] * 4 if smooth else inside
            items.append((-math.inf, points, colors))

        items.sort(key=lambda item: item[0])
        return items

    def teapot_glow_amount(self):

        return min(1.0, self.teapot_heat) if self.teapot_glow else 0.0

    def teapot_base_color(self):
        """The teapot's color, heated toward TEAPOT_HOT by the glow."""

        color = self.teapot_color
        glow = self.teapot_glow_amount() * 0.7
        return tuple(c + (h - c) * glow for c, h in zip((color.red, color.green, color.blue), TEAPOT_HOT))

    def draw_teapot(self, cr, width, height):

        self.paint_background(cr)

        if width <= 0 or height <= 0:
            return

        # Steam behind the teapot first, the rest after it.
        _, to_screen = self.teapot_projection(width, height)
        puffs = self.teapot_steam_view(to_screen, min(width, height))
        self.draw_teapot_steam(cr, [p for p in puffs if p[0] < 0])

        if self.teapot_style == "wireframe":
            self.draw_teapot_wireframe(cr, width, height)
        else:
            self.draw_teapot_surface(cr, width, height)

        self.draw_teapot_steam(cr, [p for p in puffs if p[0] >= 0])

    def teapot_steam_view(self, to_screen, size):
        """Puffs as (depth, x, y, radius, alpha), far to near."""

        world = self.teapot_world_to_view
        out = []
        for x, y, z, _, _, _, age, life, scale, strength, _, fades_in in self.teapot_puffs:
            vx, vy, vz = world(x, y, z)
            sx, sy = to_screen(vx, vy, vz)
            t = age / life
            radius = size * self.teapot_zoom * (0.025 + 0.07 * t) * scale
            # Steady puffs fade in quickly; all fade out slowly.
            alpha = (min(1.0, t * 8.0) if fades_in else 1.0) * (1.0 - t) ** 1.3 * strength
            out.append((vz, sx, sy, radius, alpha))
        out.sort()
        return out

    @staticmethod
    def draw_teapot_steam(cr, puffs):

        for _, x, y, radius, alpha in puffs:
            puff = cairo.RadialGradient(x, y, 0, x, y, radius)
            puff.add_color_stop_rgba(0.0, 1, 1, 1, alpha)
            puff.add_color_stop_rgba(0.6, 1, 1, 1, alpha * 0.45)
            puff.add_color_stop_rgba(1.0, 1, 1, 1, 0.0)
            cr.set_source(puff)
            cr.arc(x, y, radius, 0, 2 * math.pi)
            cr.fill()

    def draw_teapot_surface(self, cr, width, height):

        items = self.teapot_items(width, height)

        if self.teapot_style == "smooth":
            # One mesh pattern, patches in back-to-front order, each
            # with its own corner colors (Gouraud shading).
            mesh = cairo.MeshPattern()
            for _, points, colors in items:
                mesh.begin_patch()
                mesh.move_to(*points[0])
                for x, y in points[1:]:
                    mesh.line_to(x, y)
                for corner, (r, g, b) in enumerate(colors):
                    mesh.set_corner_color_rgb(corner, r, g, b)
                mesh.end_patch()
            cr.set_source(mesh)
            cr.paint()
            return

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(0.6)
        for _, points, (r, g, b) in items:
            cr.move_to(*points[0])
            for x, y in points[1:]:
                cr.line_to(x, y)
            cr.close_path()
            cr.set_source_rgb(r, g, b)
            cr.fill_preserve()
            cr.stroke()

    def draw_teapot_wireframe(self, cr, width, height):
        """Every patch's grid lines, see-through."""

        vertices, _, quads, lid_flags, _, _ = teapot_mesh(int(self.teapot_detail))
        rotate, to_screen = self.teapot_projection(width, height)
        screen = [to_screen(*v) for v in self.teapot_view_points(vertices, lid_flags, rotate)]

        for a, b, c, d in quads:
            cr.move_to(screen[a][0], screen[a][1])
            cr.line_to(screen[b][0], screen[b][1])
            cr.line_to(screen[c][0], screen[c][1])
            cr.line_to(screen[d][0], screen[d][1])
            cr.close_path()

        r, g, b = self.teapot_base_color()
        cr.set_source_rgba(r, g, b, 0.85)
        cr.set_line_width(max(0.75, min(width, height) / 400))
        cr.stroke()
