# kinds/__init__.py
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


"""One module per mini visualizer kind (plus shared helpers): each holds a
mixin with that kind's drawing and settings handlers. AuxVisualizerWindow
(aux_window.py) inherits them all, so every method is still self.<name>.

To add a kind: a new module here with its mixin, added to
AuxVisualizerWindow's bases; its draw function in draw_kind; its title in
mini_visualizer_base.AUX_WINDOW_TITLES; its settings in kind_settings.py."""
