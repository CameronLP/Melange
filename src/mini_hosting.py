# mini_hosting.py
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


"""A mini visualizer shown somewhere other than its own window: a cell
of the grid window (mini_grid.py) or the main window's view (Main Window
Shows). The AuxVisualizerWindow stays the owner - its state, settings,
saving and audio feed are unchanged - but it is never presented; its
canvas (the toolbar view's content: drawing area, GL canvas, FPS label)
is lent to a host Gtk.Overlay and handed back when it leaves.

Hosted canvases get the window's actions as "mini." (a canvas in
another window would otherwise resolve "win." to that window's), and
closing goes through release() - Gtk.Window.close() does nothing on a
window that was never realized."""

from gi.repository import Gio


class HostingMixin:
    """Mixed into AuxVisualizerWindow."""

    def init_hosting_state(self, slot=None):

        # The key in the main window's aux_windows: the kind, or "main"
        # for the main window's view.
        self.slot = slot or self.kind
        self.host_cell = None
        self.hosted_content = None
        self.host_on_release = None

        close = Gio.SimpleAction.new("close-hosted", None)
        close.connect("activate", lambda *args: self.close())
        self.add_action(close)

    def lend_canvas(self, cell, on_release=None):
        """Move the canvas into `cell` (a Gtk.Overlay). `on_release`
        is called with this window when it's closed while hosted, so
        the host can drop the cell."""

        content = self.toolbar_view.get_content()
        self.toolbar_view.set_content(None)
        content.insert_action_group("mini", self)
        cell.set_child(content)
        self.host_cell = cell
        self.hosted_content = content
        self.host_on_release = on_release
        self.update_settings_parent()

    def take_back_canvas(self):
        """Back into this window's own toolbar view."""

        if self.host_cell is None:
            return
        content = self.hosted_content
        self.host_cell.set_child(None)
        content.insert_action_group("mini", None)
        self.toolbar_view.set_content(content)
        self.host_cell = self.hosted_content = self.host_on_release = None
        self.update_settings_parent()

    def update_settings_parent(self):

        # A settings dialog open on the old parent would be stranded.
        if getattr(self, "settings_dialog", None) is not None:
            self.settings_dialog.close()

    def is_hosted(self):

        return self.host_cell is not None

    def dialog_parent(self):

        if self.host_cell is not None:
            root = self.host_cell.get_root()
            if root is not None:
                return root
        return self

    def close(self):

        if self.host_cell is not None or not self.get_realized():
            self.release()
            return
        super().close()

    def release(self):
        """Close for a hosted (never presented) window: the canvas
        leaves its host first, so nothing outlives the window."""

        if getattr(self, "_released", False):
            return
        self._released = True
        callback = self.host_on_release
        if self.hosted_content is not None:
            # The muxer holds 4 handlers on this window (the action
            # group); drop them now, before dispose strips them and the
            # muxer warns trying to disconnect them later.
            self.hosted_content.insert_action_group("mini", None)
        if self.host_cell is not None:
            self.host_cell.set_child(None)
            self.host_cell = None
        if callback is not None:
            callback(self)
        self.on_close_request(self)
