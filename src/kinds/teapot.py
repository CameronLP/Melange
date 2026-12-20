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

from collections import deque
from functools import lru_cache
import math

import cairo
from gi.repository import Gdk, GLib

from melange.aux_common import VU_GAIN, rms
from melange.kinds.teapot_data import TEAPOT_PATCHES, TEAPOT_POINTS
from melange.mini_visualizer_base import MAIN_PALETTE_VERSION, VIEW_DEFAULTS


# Camera distance for the perspective, in teapot radii (the model is
# scaled to fit a unit sphere).
TEAPOT_CAMERA_DISTANCE = 4.0

# How high the lid hops on a full beat, in teapot radii.
TEAPOT_LID_HOP = 0.22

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
    return tuple(vertices), tuple(normals), tuple(quads), tuple(lid), opening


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
        self.teapot_beat_cooldown = 0.0
        self.teapot_energy_history = deque(maxlen=60)
        self.teapot_timer = None
        self.teapot_drawn_palette = None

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

        # Lid: a beat (a jump above the recent average, as in DVD
        # Bounce) throws it up; gravity brings it back down.
        if self.teapot_lid_hop:
            history = self.teapot_energy_history
            average = sum(history) / len(history) if history else 0.0
            history.append(raw)
            self.teapot_beat_cooldown = max(0.0, self.teapot_beat_cooldown - dt)
            if (
                self.teapot_beat_cooldown <= 0.0
                and self.teapot_lid <= 0.0
                and raw > 0.08
                and raw > average * self.teapot_beat_sensitivity
                and self.teapot_reactivity > 0
            ):
                # Up and back down in about a third of a second.
                self.teapot_lid_velocity = 6.0 * min(1.5, self.teapot_reactivity)
                self.teapot_beat_cooldown = 0.12
        if self.teapot_lid > 0.0 or self.teapot_lid_velocity > 0.0:
            self.teapot_lid_velocity -= 36.0 * dt
            self.teapot_lid = max(0.0, self.teapot_lid + self.teapot_lid_velocity * dt)
            if self.teapot_lid == 0.0:
                self.teapot_lid_velocity = 0.0
            moved = True

        # Matching the main visualizer: its color moved.
        if self.color_sync > 0 and self.teapot_drawn_palette != MAIN_PALETTE_VERSION[0]:
            self.teapot_drawn_palette = MAIN_PALETTE_VERSION[0]
            moved = True

        # Nothing changes while it stands still: don't redraw.
        if moved:
            self.drawing_area.queue_draw()
        return True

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
        cx = width / 2 + self.teapot_pan_x * width
        cy = height / 2 + self.teapot_pan_y * height
        distance = TEAPOT_CAMERA_DISTANCE

        def rotate(x, y, z):
            x1 = x * ca - y * sa
            y1 = x * sa + y * ca
            # Screen right x1, up z, toward the viewer -y1; then the
            # camera tilts down by the elevation.
            return x1, z * ce + y1 * se, -y1 * ce + z * se

        def to_screen(vx, vy, vz):
            f = distance / (distance - vz)
            return cx + vx * f * scale, cy - vy * f * scale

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

        vertices, normals, quads, lid_flags, opening = teapot_mesh(int(self.teapot_detail))
        rotate, to_screen = self.teapot_projection(width, height)
        view = self.teapot_view_points(vertices, lid_flags, rotate)
        screen = [to_screen(*v) for v in view]
        view_normals = [rotate(*n) for n in normals]

        color = self.teapot_color
        base = (color.red, color.green, color.blue)
        lx, ly, lz = TEAPOT_LIGHT
        hx, hy, hz = TEAPOT_HALF_VECTOR
        glossy = self.teapot_glossy

        def shade(n):
            diffuse = max(0.0, n[0] * lx + n[1] * ly + n[2] * lz)
            light = 0.24 + 0.76 * diffuse
            highlight = 0.0
            if glossy:
                highlight = max(0.0, n[0] * hx + n[1] * hy + n[2] * hz) ** 48 * 0.7
            return tuple(min(1.0, c * light + highlight) for c in base)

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

    def draw_teapot(self, cr, width, height):

        self.paint_background(cr)

        if width <= 0 or height <= 0:
            return

        if self.teapot_style == "wireframe":
            self.draw_teapot_wireframe(cr, width, height)
            return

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

        vertices, _, quads, lid_flags, _ = teapot_mesh(int(self.teapot_detail))
        rotate, to_screen = self.teapot_projection(width, height)
        screen = [to_screen(*v) for v in self.teapot_view_points(vertices, lid_flags, rotate)]

        for a, b, c, d in quads:
            cr.move_to(screen[a][0], screen[a][1])
            cr.line_to(screen[b][0], screen[b][1])
            cr.line_to(screen[c][0], screen[c][1])
            cr.line_to(screen[d][0], screen[d][1])
            cr.close_path()

        color = self.teapot_color
        cr.set_source_rgba(color.red, color.green, color.blue, 0.85)
        cr.set_line_width(max(0.75, min(width, height) / 400))
        cr.stroke()
