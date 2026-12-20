# kinds/dvd.py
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


"""DVD Bounce."""

import colorsys
import json
from pathlib import Path
import math
import operator
import cmath
import ctypes
from array import array
import random
import time
from collections import deque

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")

from melange.cursor_hider import FullscreenCursorHider
from melange.mini_gl import MiniGLCanvas, wants_gl
from gi.repository import Gtk, Adw, Gdk, Gio, GLib, GdkPixbuf, GObject
import cairo

# Shared window behaviour, colours and settings persistence (step 1 of
# splitting this module up); window.py's imports of the last two still
# come through here.
from melange.mini_visualizer_base import (
    AUX_MIN_HEIGHT,
    AUX_MIN_WIDTH,
    AUX_WINDOW_TITLES,
    BACKGROUND_CHOICES,
    MAIN_DOMINANT,
    MAIN_PALETTE_VERSION,
    METER_STYLE_CHOICES,
    MiniVisualizerWindow,
    make_fps_label,
    keep_below_header,
    PALETTE_CHOICES,
    PALETTE_STOPS,
    PEAK_HOLD_COLOR_CHOICES,
    PEAK_HOLD_TINT_CHOICES,
    SAVED_SETTINGS,
    STYLE_CHOICES,
    VIEW_DEFAULTS,
    VIEW_HINT,
    VIEW_KINDS,
    _PALETTE_LUTS,
    decode_setting,
    encode_setting,
    gradient_color,
    palette_color,
    saved_kind_settings,
    reset_all_saved_settings,
    scale_level_for_color,
    update_main_visualizer_palette,
)


# Oscilloscope: how many past samples are kept in its rolling buffer
# (push_audio appends into it) versus how many of those are actually
# shown at once (the "time base" - user-adjustable, see below). The
# buffer needs to hold more than the display window so a trigger point
# can be searched for with enough trailing samples left to fill a full
# display window past it (see find_trigger_index).

from melange.aux_common import (  # noqa: F401 - shared constants and helpers
    SCOPE_BUFFER_SAMPLES,
    SCOPE_DEFAULT_TIME_BASE,
    DVD_TEXT_ICON,
    DVD_LOGO_RESOURCE,
    DVD_LOGO_ASPECT,
    TUX_ICON,
    TUX_RESOURCE,
    TUX_ASPECT,
    DVD_ICON_CHOICES,
    DVD_BASE_SIZE,
    DVD_BOUNCE_COLOR_HEXES,
    DVD_TICK_INTERVAL_MS,
    VU_STYLE_CHOICES,
    SPECTRUM_STYLE_CHOICES,
    SPECTRUM_GRADIENT_CHOICES,
    LED_PEAK_STYLE_CHOICES,
    SPECTROGRAM_COLUMNS,
    SPECTROGRAM_FRAME_INTERVAL,
    WATERFALL_ROWS,
    WATERFALL_FRAME_INTERVAL,
    SAMPLE_RATE,
    VU_GAIN,
    FFT_SIZE,
    RAINBOW_RUN_STEPS,
    rainbow_run_key,
    rainbow_run_level,
    SPECTRAL_AUX_KINDS,
    MONO_ONLY_AUX_KINDS,
    _HANN_WINDOW,
    random_bounce_color,
    rms,
    _FFT_TABLES,
    _fft_tables,
    _complex_fft_in_place,
    real_fft_magnitudes,
    _GST_FFT,
    _gst_fft,
    GST_FFT_WINDOW_HANN,
    spectrum_magnitudes,
    SharedSpectrum,
    NARROW_HEADER_WIDTH,
    close_only_layout,
)


class DVDMixin:
    """DVD Bounce. Mixed into AuxVisualizerWindow."""

    def on_icon_changed(self, dropdown, param):

        index = dropdown.get_selected()

        if index < 0 or index >= len(DVD_ICON_CHOICES):
            return

        self.icon_name = DVD_ICON_CHOICES[index][0]
        self._icon_cache_key = None
        self.drawing_area.queue_draw()

    def on_dvd_speed_changed(self, scale):

        self.dvd_speed_scale = scale.get_value()

    def on_dvd_base_size_changed(self, scale):

        self.dvd_base_size = scale.get_value()

    def on_dvd_reactivity_changed(self, scale):

        self.dvd_reactivity = scale.get_value()

    def on_dvd_beats_enabled_changed(self, switch, param):

        self.dvd_beats_enabled = switch.get_active()

        if not self.dvd_beats_enabled:
            self.dvd_beat_pulse = 0.0
            self.dvd_energy_history.clear()

    def on_dvd_beat_sensitivity_changed(self, scale):

        self.dvd_beat_sensitivity = scale.get_value()

    def dvd_tick(self):

        width = self.drawing_area.get_width()
        height = self.drawing_area.get_height()

        # Not yet allocated a real size (window still opening) -
        # nothing to bounce inside of yet. Keep the timer alive
        # (GLib.timeout_add semantics: True = call again) rather than
        # giving up, since this is purely a startup race, not a
        # reason to stop animating for the rest of the window's life.
        if width <= 0 or height <= 0:
            return True

        dt = self.tick_interval_ms() / 1000.0

        raw_level = max(rms(self.left), rms(self.right)) * VU_GAIN

        self.dvd_level = max(raw_level, self.dvd_level * 0.9)
        level = min(self.dvd_level, 1.0)

        # Beat pulse: a separate, snappier reaction layered on top of
        # the continuous level-driven scaling below - "how loud right
        # now" (level, VU-meter-style attack/decay) doesn't capture
        # "a beat just hit", which is a sudden jump *above the recent
        # average*, not just a loud moment (a sustained loud passage
        # has high level throughout but no discrete beats in that
        # sense). Same rolling-average-comparison idea as the app's
        # own Energy Threshold beat detector (docs/beat-detection.md),
        # kept self-contained here rather than reusing that one - it
        # runs JS-side, driven off a different tap of the audio graph,
        # with no existing path forwarding its detections to aux
        # windows.
        if self.dvd_beats_enabled:

            self.dvd_energy_history.append(raw_level)

            average = (
                sum(self.dvd_energy_history) / len(self.dvd_energy_history)
                if self.dvd_energy_history else 0.0
            )

            self.dvd_beat_cooldown = max(0.0, self.dvd_beat_cooldown - dt)

            if (
                self.dvd_beat_cooldown <= 0.0
                and raw_level > 0.08
                and raw_level > average * self.dvd_beat_sensitivity
            ):
                self.dvd_beat_pulse = 1.0
                # A floor under how often a beat can retrigger - purely
                # a debounce (one real hit's rising edge shouldn't
                # count as several beats in a row), not a tempo
                # estimate.
                self.dvd_beat_cooldown = 0.12
            else:
                self.dvd_beat_pulse *= 0.8

        else:
            self.dvd_beat_pulse = 0.0

        speed = self.dvd_speed_scale * (1.0 + level * 1.5 * self.dvd_reactivity)

        new_size = self.dvd_base_size * (
            1.0
            + level * 0.35 * self.dvd_reactivity
            + self.dvd_beat_pulse * 0.6 * self.dvd_reactivity
        )

        # dvd_x/dvd_y are the bounding box's top-left corner (that's
        # what the wall-collision checks below, and every draw
        # function, treat them as) - growing/shrinking dvd_size alone
        # would visibly expand the icon from that corner instead of
        # its center. Shifting the corner by half of whatever the size
        # just changed by keeps the box's center fixed across the
        # resize, which is what actually reads as "the icon pulses
        # from its center" - a purely cosmetic correction, doesn't
        # change anything about how the box moves or bounces.
        # Never bigger than half the window, so it can still bounce.
        new_size = min(new_size, self.dvd_max_size(width, height))

        size_delta = new_size - self.dvd_size
        self.dvd_x -= size_delta / 2
        self.dvd_y -= size_delta / 2
        self.dvd_size = new_size

        self.dvd_x += self.dvd_vx * dt * speed
        self.dvd_y += self.dvd_vy * dt * speed

        bounced = False

        if self.dvd_x <= 0:
            self.dvd_x = 0.0
            self.dvd_vx = abs(self.dvd_vx)
            bounced = True
        elif self.dvd_x + self.dvd_size >= width:
            self.dvd_x = width - self.dvd_size
            self.dvd_vx = -abs(self.dvd_vx)
            bounced = True

        if self.dvd_y <= 0:
            self.dvd_y = 0.0
            self.dvd_vy = abs(self.dvd_vy)
            bounced = True
        elif self.dvd_y + self.dvd_size >= height:
            self.dvd_y = height - self.dvd_size
            self.dvd_vy = -abs(self.dvd_vy)
            bounced = True

        if bounced:
            self.dvd_color = random_bounce_color()

        self.drawing_area.queue_draw()

        return True

    def load_dvd_icon(self, size):

        # Cached across frames (called every tick, ~60/sec) - only
        # actually reloaded from the icon theme/disk when the chosen
        # icon or the (audio-reactive, so constantly-changing) pixel
        # size genuinely changes.
        cache_key = (self.icon_name, size)

        if cache_key == self._icon_cache_key:
            return self._icon_pixbuf

        pixbuf = None

        try:
            icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())

            paintable = icon_theme.lookup_icon(
                self.icon_name, None, size, 1,
                Gtk.TextDirection.NONE, 0
            )

            icon_file = paintable.get_file() if paintable is not None else None

            if icon_file is not None and icon_file.get_path():
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    icon_file.get_path(), size, size
                )

        # Icon lookup/decoding failing (a theme missing every
        # fallback name, an unreadable file) shouldn't take the whole
        # window down - draw_dvd_bounce falls back to a plain circle
        # when this returns None.
        except GLib.Error:
            pixbuf = None

        self._icon_cache_key = cache_key
        self._icon_pixbuf = pixbuf

        return pixbuf

    def load_dvd_logo_pixbuf(self, size):

        # The real DVD logo (public-domain vector, below the copyright
        # threshold of originality - see DVD_LOGO_RESOURCE) bundled
        # into the app's own gresource rather than the icon theme,
        # since it's not something any system icon theme would ever
        # ship. Cached the same way load_dvd_icon caches theme lookups
        # - this is called every tick (~60/sec) and size is
        # continuously audio-reactive.
        #
        # Because size changes almost every tick, a cache keyed on the
        # exact size missed nearly every time and re-rasterized the SVG
        # each frame (~770 times per 30s in a profile). Now it's
        # rasterized at size rounded *up* to the next 16px step, a few
        # of those are kept, and draw_dvd_text_logo scales down to the
        # exact size - same smooth size animation, a handful of
        # rasterizations instead of one per frame.
        size = -(-max(1, int(size)) // 16) * 16

        if size in self._dvd_logo_cache:
            return self._dvd_logo_cache[size]

        pixbuf = None

        try:
            # The real logo's own aspect ratio (~2.27:1, wide) -
            # rendered to fit the bounce bbox's width rather than
            # stretched into a square.
            target_h = max(1, int(size / DVD_LOGO_ASPECT))

            pixbuf = GdkPixbuf.Pixbuf.new_from_resource_at_scale(
                DVD_LOGO_RESOURCE, size, target_h, True
            )

        # Missing gdk-pixbuf SVG loader (needs librsvg/gdk-pixbuf's
        # loaders-svg module - not guaranteed present on every system)
        # is the realistic failure case here, not a bad resource path
        # (that's a packaging bug, not a runtime condition to hide) -
        # draw_dvd_text_logo falls back to the hand-drawn wordmark
        # plate either way.
        except GLib.Error:
            pixbuf = None

        if len(self._dvd_logo_cache) >= 8:
            self._dvd_logo_cache.pop(next(iter(self._dvd_logo_cache)))

        self._dvd_logo_cache[size] = pixbuf

        return pixbuf

    def draw_dvd_text_logo(self, cr, size):

        pixbuf = self.load_dvd_logo_pixbuf(size)

        if pixbuf is not None:

            # The cached pixbuf is rasterized at size rounded up to a
            # 16px step (see load_dvd_logo_pixbuf) - scale it back down
            # to the exact requested size.
            scale = size / (-(-max(1, int(size)) // 16) * 16)

            cr.save()
            cr.translate(
                self.dvd_x, self.dvd_y + (size - pixbuf.get_height() * scale) / 2
            )
            cr.scale(scale, scale)

            # Recolored the same way draw_dvd_bounce recolors a
            # symbolic icon - the real logo's path is a plain black
            # fill on transparent, so its own alpha channel works
            # directly as a mask for a flat fill in the current bounce
            # color.
            cr.push_group()
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
            cr.paint()
            mask = cr.pop_group()

            cr.set_source_rgba(
                self.dvd_color.red, self.dvd_color.green, self.dvd_color.blue, 1.0
            )
            cr.mask(mask)

            cr.restore()
            return

        # Fallback: the real logo failed to load (see
        # load_dvd_logo_pixbuf) - an original hand-drawn "DVD"
        # wordmark plate stands in, so the window still shows
        # something recognizable either way.
        cr.save()
        cr.translate(self.dvd_x, self.dvd_y)

        # A wide plate rather than the square bounding box dvd_tick
        # collides against - "DVD" reads as a wordmark, not a square
        # icon - centered vertically within that square so the
        # collision math elsewhere doesn't need to know about it.
        box_w = size
        box_h = size * 0.5
        box_y = (size - box_h) / 2
        radius = box_h * 0.2

        self.rounded_rect_path(cr, 0, box_y, box_w, box_h, radius)
        cr.set_source_rgba(
            self.dvd_color.red, self.dvd_color.green, self.dvd_color.blue, 1.0
        )
        cr.fill()

        cr.select_font_face(
            "sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD
        )
        cr.set_font_size(box_h * 0.55)

        extents = cr.text_extents("DVD")

        text_x = box_w / 2 - extents.width / 2 - extents.x_bearing
        text_y = box_y + box_h / 2 - extents.height / 2 - extents.y_bearing

        cr.set_source_rgb(1, 1, 1)
        cr.move_to(text_x, text_y)
        cr.show_text("DVD")

        cr.restore()

    def ellipse_path(self, cr, cx, cy, rx, ry):

        cr.new_sub_path()
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.close_path()

    def load_tux_pixbuf(self, size):

        # The real Tux (see TUX_ICON above), bundled into the app's
        # own gresource. Cached the same way load_dvd_logo_pixbuf
        # caches its lookup - called every tick (~60/sec) with a
        # continuously audio-reactive size.
        cache_key = ("__tux_resource__", size)

        if cache_key == self._icon_cache_key:
            return self._icon_pixbuf

        pixbuf = None

        try:
            # Tux's own aspect ratio (216x256, taller than wide) -
            # fit to the bounce bbox's height rather than stretched
            # into a square.
            target_w = max(1, int(size * TUX_ASPECT))

            pixbuf = GdkPixbuf.Pixbuf.new_from_resource_at_scale(
                TUX_RESOURCE, target_w, size, True
            )

        # Same realistic failure case as load_dvd_logo_pixbuf - a
        # missing gdk-pixbuf SVG loader, not a bad resource path.
        except GLib.Error:
            pixbuf = None

        self._icon_cache_key = cache_key
        self._icon_pixbuf = pixbuf

        return pixbuf

    def draw_tux_icon(self, cr, size):

        pixbuf = self.load_tux_pixbuf(size)

        if pixbuf is not None:

            cr.save()
            cr.translate(
                self.dvd_x + (size - pixbuf.get_width()) / 2,
                self.dvd_y + (size - pixbuf.get_height()) / 2
            )

            # Shown as-is, not recolored - Tux is genuinely full-color
            # (confirmed via its own SVG fill attributes), the same
            # treatment draw_dvd_bounce already gives the full-color
            # app-logo option. A real Tux doesn't change color when it
            # bounces off a wall, only the DVD wordmark does.
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
            cr.paint()

            cr.restore()
            return

        # Fallback: the real artwork failed to load (see
        # load_tux_pixbuf) - an original, simplified penguin doodle
        # stands in, not a reproduction of Tux's actual official
        # artwork - laid out in a 0..1 unit square, then scaled up to
        # the current bounce size. Fixed colors throughout (like the
        # app-logo branch of draw_dvd_bounce) rather than tinted by
        # dvd_color, for the same reason as the real artwork above.
        cr.save()
        cr.translate(self.dvd_x, self.dvd_y)
        cr.scale(size, size)

        # Body.
        self.ellipse_path(cr, 0.5, 0.58, 0.36, 0.4)
        cr.set_source_rgb(0.06, 0.06, 0.08)
        cr.fill()

        # Head.
        self.ellipse_path(cr, 0.5, 0.2, 0.19, 0.19)
        cr.set_source_rgb(0.06, 0.06, 0.08)
        cr.fill()

        # Belly.
        self.ellipse_path(cr, 0.5, 0.64, 0.2, 0.28)
        cr.set_source_rgb(0.97, 0.97, 0.95)
        cr.fill()

        # Feet.
        self.ellipse_path(cr, 0.37, 0.98, 0.09, 0.035)
        cr.set_source_rgb(0.95, 0.65, 0.1)
        cr.fill()

        self.ellipse_path(cr, 0.63, 0.98, 0.09, 0.035)
        cr.set_source_rgb(0.95, 0.65, 0.1)
        cr.fill()

        # Beak.
        cr.move_to(0.5, 0.22)
        cr.line_to(0.58, 0.27)
        cr.line_to(0.5, 0.32)
        cr.close_path()
        cr.set_source_rgb(0.95, 0.65, 0.1)
        cr.fill()

        # Eyes.
        self.ellipse_path(cr, 0.43, 0.15, 0.045, 0.05)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()

        self.ellipse_path(cr, 0.43, 0.16, 0.02, 0.022)
        cr.set_source_rgb(0.05, 0.05, 0.05)
        cr.fill()

        cr.restore()

    def dvd_max_size(self, width, height):
        """dvd_size is the logo's width (DVD), height (Tux) or side."""

        if self.icon_name == DVD_TEXT_ICON:
            return max(8.0, min(width * 0.5, height * 0.5 * DVD_LOGO_ASPECT))
        if self.icon_name == TUX_ICON:
            return max(8.0, min(height * 0.5, width * 0.5 / TUX_ASPECT))
        return max(8.0, min(width, height) * 0.5)

    def draw_dvd_bounce(self, cr, width, height):

        self.paint_background(cr)

        size = max(1, int(self.dvd_size))

        if self.icon_name == DVD_TEXT_ICON:
            self.draw_dvd_text_logo(cr, size)
            return

        if self.icon_name == TUX_ICON:
            self.draw_tux_icon(cr, size)
            return

        pixbuf = self.load_dvd_icon(size)

        if pixbuf is None:
            cr.set_source_rgba(
                self.dvd_color.red, self.dvd_color.green, self.dvd_color.blue, 0.9
            )
            cr.arc(
                self.dvd_x + size / 2, self.dvd_y + size / 2, size / 2,
                0, 2 * math.pi
            )
            cr.fill()
            return

        cr.save()
        cr.translate(self.dvd_x, self.dvd_y)

        if self.icon_name.endswith("-symbolic"):

            # Symbolic icons are monochrome-on-transparent by design,
            # meant to be recolored by whatever's displaying them
            # (normally done via GTK's own CSS "symbolic color"
            # machinery, which a plain GdkPixbuf load bypasses
            # entirely). Recreating that here: paint the pixbuf into
            # an offscreen group, then use that group's own alpha
            # channel as a mask for a flat fill in the bounce color -
            # same push_group/mask technique the mirror-reflection
            # fade already uses elsewhere in this file.
            cr.push_group()
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
            cr.paint()
            mask = cr.pop_group()

            cr.set_source_rgba(
                self.dvd_color.red, self.dvd_color.green, self.dvd_color.blue, 1.0
            )
            cr.mask(mask)

        else:
            # A full-color icon (the app logo, by default) - shown as-
            # is rather than recolored, the same way a real DVD logo
            # keeps its own printed colors and only the screensaver's
            # ambient tint/background changes.
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
            cr.paint()

        cr.restore()
