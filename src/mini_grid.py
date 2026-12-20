# mini_grid.py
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


"""One window tiling every open mini visualizer (Visualizers > Show in
One Window). Each cell holds a mini visualizer's canvas, lent by its
AuxVisualizerWindow (mini_hosting.py), with its name and Settings /
Close buttons over it on hover. The tiling picks the column count that
keeps cells closest to the window's own shape."""

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from melange.mini_visualizer_base import AUX_WINDOW_TITLES

GRID_GAP = 4


class MiniGridWindow(Adw.ApplicationWindow):

    def __init__(self, primary, size=None):

        super().__init__(application=primary.get_application(), title="Mini Visualizers")
        self.primary = primary
        self.cells = {}            # kind -> (aux window, frame widget, cell)
        self.columns = 0
        self.arranged = 0
        width, height = size if size else (900, 560)
        self.set_default_size(width, height)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        view.add_top_bar(header)
        self.grid = Gtk.Grid(
            row_spacing=GRID_GAP, column_spacing=GRID_GAP,
            row_homogeneous=True, column_homogeneous=True,
            margin_start=GRID_GAP, margin_end=GRID_GAP,
            margin_top=GRID_GAP, margin_bottom=GRID_GAP,
        )
        self.empty = Adw.StatusPage(
            title="No Mini Visualizers",
            description="Turn some on in the sidebar's Visualizers section.",
            icon_name="view-grid-symbolic",
        )
        self.stack = Gtk.Stack()
        self.stack.add_named(self.empty, "empty")
        self.stack.add_named(self.grid, "grid")
        view.set_content(self.stack)
        self.set_content(view)

        self.connect("close-request", self.on_close_request)
        self.connect("notify::default-width", lambda *args: self.arrange())
        self.connect("notify::default-height", lambda *args: self.arrange())

    def add_mini(self, aux):
        """Lend `aux`'s canvas to a new cell."""

        cell = Gtk.Overlay()
        frame = Gtk.Overlay()
        frame.add_css_class("mini-grid-cell")
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        frame.set_child(cell)
        frame.set_hexpand(True)
        frame.set_vexpand(True)

        # Name and buttons, shown while the pointer is over the cell.
        bar = Gtk.Box(spacing=4, halign=Gtk.Align.FILL, valign=Gtk.Align.START)
        bar.set_margin_start(6)
        bar.set_margin_end(6)
        bar.set_margin_top(6)
        name = Gtk.Label(label=AUX_WINDOW_TITLES.get(aux.kind, aux.kind), xalign=0, hexpand=True)
        name.add_css_class("osd")
        name.add_css_class("mini-grid-name")
        settings = Gtk.Button(icon_name="applications-system-symbolic", tooltip_text="Settings")
        settings.add_css_class("osd")
        settings.add_css_class("circular")
        settings.connect("clicked", lambda button: aux.on_settings_button_clicked(button))
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Close")
        close.add_css_class("osd")
        close.add_css_class("circular")
        close.connect("clicked", lambda button: self.primary.set_mini_open(aux.kind, False))
        bar.append(name)
        bar.append(settings)
        bar.append(close)
        bar.set_visible(False)
        frame.add_overlay(bar)

        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *args: bar.set_visible(True))
        hover.connect("leave", lambda *args: bar.set_visible(False))
        frame.add_controller(hover)

        aux.lend_canvas(cell, on_release=self.mini_released)
        self.cells[aux.kind] = (aux, frame, cell)
        self.arrange()

    def remove_mini(self, kind, give_back=True):
        """Take a cell out; with give_back, its canvas goes back to its
        own window (for showing it there)."""

        entry = self.cells.pop(kind, None)
        if entry is None:
            return
        aux, frame, cell = entry
        if give_back:
            aux.take_back_canvas()
        self.grid.remove(frame)
        self.arrange()

    def mini_released(self, aux):

        entry = self.cells.pop(aux.kind, None)
        if entry is not None:
            self.grid.remove(entry[1])
            self.arrange()

    def best_columns(self, count):

        width = max(1, self.get_width() or self.get_default_size()[0])
        height = max(1, (self.get_height() or self.get_default_size()[1]) - 46)
        best, best_score = 1, math.inf
        for columns in range(1, count + 1):
            rows = math.ceil(count / columns)
            cell_w, cell_h = width / columns, height / rows
            # Closest to a 4:3 cell, with a small cost for empty cells.
            score = abs(math.log((cell_w / cell_h) / (4 / 3))) + 0.15 * (rows * columns - count)
            if score < best_score:
                best, best_score = columns, score
        return best

    def arrange(self):

        frames = [frame for _, frame, _ in self.cells.values()]
        self.stack.set_visible_child_name("grid" if frames else "empty")
        if not frames:
            return
        columns = self.best_columns(len(frames))
        placed = [frame.get_parent() is self.grid for frame in frames]
        if columns == self.columns and all(placed) and len(frames) == self.arranged:
            return
        for frame in frames:
            if frame.get_parent() is self.grid:
                self.grid.remove(frame)
        for index, frame in enumerate(frames):
            self.grid.attach(frame, index % columns, index // columns, 1, 1)
        self.columns = columns
        self.arranged = len(frames)

    def kinds(self):

        return list(self.cells)

    def on_close_request(self, window):

        # Closing the grid closes what's in it (their switches go off).
        for kind in list(self.cells):
            self.primary.set_mini_open(kind, False)
        self.primary.mini_grid_closed(self)
        return False
