# aux_window.py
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

# TODO: organization, simplify, and harmonize mini viz settings.
# The per-kind settings (build_settings_controls, build_extra_controls,
# build_color_controls, build_shared_controls) have grown organically and
# duplicate logic. Split into declarative specs per kind, consistent row
# builders, and a single settings page assembler.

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

# Each kind's drawing and settings handlers (see melange/kinds/__init__.py).
from melange.kinds.view3d import View3DMixin
from melange.kinds.meters import MeterMixin
from melange.kinds.vu import VUMixin
from melange.kinds.peak import PeakMixin
from melange.kinds.scopes import ScopeMixin
from melange.kinds.oscilloscope import OscilloscopeMixin
from melange.kinds.xy import XYScopeMixin
from melange.kinds.vectorscope import VectorScopeMixin
from melange.kinds.spectrum import SpectrumMixin
from melange.kinds.spectrogram import SpectrogramMixin
from melange.kinds.waterfall import WaterfallMixin
from melange.kinds.dvd import DVDMixin
from melange.kinds.boing import BoingMixin
from melange.kinds.teapot import TeapotMixin


class AuxVisualizerWindow(
    View3DMixin,
    MeterMixin,
    VUMixin,
    PeakMixin,
    ScopeMixin,
    OscilloscopeMixin,
    XYScopeMixin,
    VectorScopeMixin,
    SpectrumMixin,
    SpectrogramMixin,
    WaterfallMixin,
    DVDMixin,
    BoingMixin,
    TeapotMixin,
    MiniVisualizerWindow,
):

    def __init__(self, primary, kind, **kwargs):

        super().__init__(
            application=primary.get_application(),
            **kwargs
        )

        self.primary = primary
        self.kind = kind
        self.hide_timer = None
        self.mouse_over_toolbar = False

        # DVD Bounce wants more room to actually bounce around in, and
        # the rotatable 3D kinds read as a cramped sliver at the
        # default size, than the other, mostly-fixed-layout aux
        # windows.
        if kind == "dvd":
            self.set_default_size(480, 320)
        elif kind == "boing":
            self.set_default_size(420, 320)
        elif kind == "teapot":
            self.set_default_size(420, 340)
        elif kind == "waterfall":
            self.set_default_size(520, 360)
        elif kind in ("xy", "vectorscope"):
            self.set_default_size(400, 400)
        else:
            self.set_default_size(360, 220)

        self.save_timer = None
        saved = saved_kind_settings(kind)
        size = saved.get("window_size")

        if (
            isinstance(size, list) and len(size) == 2
            and all(isinstance(n, int) for n in size)
        ):
            self.set_default_size(max(size[0], AUX_MIN_WIDTH), max(size[1], AUX_MIN_HEIGHT))

        self.set_title(AUX_WINDOW_TITLES[kind])

        # libadwaita windows default to a 360x200 minimum; these can be
        # much smaller (e.g. a narrow VU or Peak meter strip).
        self.set_size_request(AUX_MIN_WIDTH, AUX_MIN_HEIGHT)

        # Same auto-hiding header as the main window/mirror windows
        # (see mouse_move/hide_toolbar below) - these are meant to sit
        # in a corner of the screen alongside the visualizer without a
        # permanently-visible title bar competing for attention.
        self.toolbar_view = Adw.ToolbarView()
        self.toolbar_view.set_extend_content_to_top_edge(True)

        self.header = Adw.HeaderBar()
        self.header.add_css_class("melange-header")
        self.header.set_show_title(True)

        self.color = Gdk.RGBA()
        self.color.parse("#33cc55")

        # Rainbow mode draws the trace as many short per-point-colored
        # segments instead of one continuous stroke - cheap for X-Y
        # Scope/Vector Scope (bounded by the current audio chunk size)
        # but Oscilloscope's Time Base can run up to 2048 points per
        # channel, which would mean thousands of tiny stroke() calls
        # every redraw at the same unthrottled audio-chunk-driven rate
        # already flagged as the likely cause of the flat Spectrogram's
        # own reported lag - defaulting Oscilloscope to Solid instead
        # avoids reintroducing that exact class of problem; Rainbow is
        # still there to opt into. Vector Scope and X-Y Scope also
        # default to Solid, on request - Vector Scope's persistence-
        # trail cloud reads more clearly as one coherent shape in a
        # single color than with each dot's color cycling
        # independently, and X-Y Scope's classic look is the plain
        # green Lissajous trace (self.color's own default, "#33cc55"),
        # not a rainbow one.
        # Colors: Style (Solid / Gradient / Classic for meters), and the
        # Gradient for line kinds (heatmap kinds have their own
        # *_palette). color_mode is what the drawing code reads - see
        # the property below.
        self._color_mode_override = None
        self.color_style = "classic" if kind in ("vu", "peak", "spectrum") else "solid"
        self.line_gradient = "rainbow"
        self.line_color_lo = Gdk.RGBA()
        self.line_color_lo.parse("#1a3cff")
        self.line_color_hi = Gdk.RGBA()
        self.line_color_hi.parse("#ff3cc8")

        # Shared settings (every kind) - see build_shared_controls.
        self.background_mode = "system"
        self.main_bg_plain = False
        self.background_color = Gdk.RGBA()
        # Starts as the theme's canvas shade (DVD: its near-black).
        if kind == "dvd":
            self.background_color.parse("#0d0d0d")
        else:
            r, g, b = self.theme_background_rgb()
            self.background_color.red, self.background_color.green, self.background_color.blue = r, g, b
            self.background_color.alpha = 1.0
        self.gain = 1.0
        self._shared_magnitudes = None
        self._dirty_timer = None
        self.frame_rate_cap = 30
        self.last_draw_queued = 0.0
        self.compact_mode = False

        # Spectrum-type kinds: the frequency span shown (log-spaced).
        self.freq_min = 20.0
        self.freq_max = SAMPLE_RATE / 2

        # X-Y Scope: rotate 45 degrees (mid up, side across) - the
        # standard goniometer view.
        self.xy_goniometer = False

        # Vector Scope: scale the cloud to recent loudness (fast attack,
        # ~2s release) so it neither presses into the edges on loud
        # masters nor shrinks to a dot on quiet ones.
        self.vector_auto_gain = True
        self.vector_envelope = 0.0

        # Oscilloscope trace thickness (px).
        self.scope_line_width = 1.2

        # Peak meter: "db" (-60..0 dBFS, the default) or "linear".
        self.peak_scale = "db"

        # Colors: blend toward the main visualizer's (0 = own colors,
        # 1 = fully matched), and flip palettes/gradients end to end.
        self.color_sync = 0.0
        self.reverse_colors = False
        self.color_signature = None
        self.effective_signatures = {}

        # Waterfall can turn slowly on its own.
        self.waterfall_auto_rotate = False
        self.waterfall_rotate_speed = 6.0
        self.waterfall_rotate_direction = 1
        self.view_dragging = False
        self.last_auto_rotate_time = None
        self.view_hint_shown = False

        # 3D views: where the scene sits in the window (fractions of the
        # width/height; Shift+drag, Shift+arrows, Center View = 0).
        self.waterfall_pan_x = self.waterfall_pan_y = 0.0
        self.view_panning = False
        self.pan_start = (0.0, 0.0)

        self.settings_rows = {}
        self.row_subtitles = {}
        self.settings_dialog = None
        self.zoom_scale = None
        self.context_menu = None
        self.xy_line_width = 1.0
        # 0 = All (every sample in the current audio chunk, the
        # original/default behavior) - a positive value subsamples
        # down to that many evenly-spaced points instead, requested as
        # an adjustable "number of lines drawn" control.
        self.xy_points = 0
        # Smooth Catmull-Rom curve through the plotted points instead
        # of a plain straight polyline, requested to look more like a
        # real analog scope's continuously-curving beam trace. On by
        # default (the just-requested look), toggleable back to the
        # original straight-line look on request.
        self.xy_curved = True
        # X-Y Scope/Vector Scope only - GTK4 has no window-level
        # geometry-hint/aspect-ratio API to lock an actual interactive
        # resize (confirmed via introspection: Gdk.Toplevel/Gtk.Window
        # have no such methods, unlike GTK3's old geometry hints), so
        # this is enforced at the *content* level instead - see
        # apply_aspect_letterbox - by confining what gets drawn to a
        # centered square inscribed in the drawing area, regardless of
        # what shape the window itself gets resized to. On by default,
        # matching these two kinds' new square-by-default window size.
        self.maintain_aspect_ratio = True
        # Zooms the plotted trace in/out within the fixed canvas -
        # useful to zoom in on a quiet signal that only uses a small
        # fraction of the square, or zoom out to avoid clipping a hot
        # one. Multiplies the existing auto-computed scale rather than
        # replacing it, so 1.0 (default) looks identical to before
        # this setting existed.
        self.scope_zoom = 1.0
        self.scope_scale_x = 1.0
        self.scope_scale_y = 1.0

        self.num_bars = 24
        self.decay = 0.85
        # Scope-type kinds (axis ticks/reference lines) read as more
        # useful with labels on by default than the bar/meter kinds,
        # where labels are more of an optional add-on - requested.
        self.show_labels = kind in ("xy", "oscilloscope", "vectorscope")
        self.mirror_reflection = False
        self.spectrogram_vertical = False

        # A multiplier on how often a new column/row actually gets
        # appended (update_spectrogram_columns) - >1 scrolls faster
        # (shorter effective interval), <1 slower. Doesn't touch how
        # much history SPECTROGRAM_COLUMNS keeps, just how quickly it
        # fills/scrolls through that history.
        self.spectrogram_speed = 1.0

        # Spectrogram heatmap gradient endpoints (see gradient_color) -
        # defaults approximate the look of the fixed 4-stop thermal
        # colormap this replaced (black at silence, warm red-orange at
        # full scale) without being locked to it.
        self.spectrogram_color_lo = Gdk.RGBA()
        self.spectrogram_color_lo.parse("#000000")
        self.spectrogram_color_hi = Gdk.RGBA()
        self.spectrogram_color_hi.parse("#ff3300")
        self.spectrogram_palette = "rainbow"
        self.spectrogram_color_ceiling = 1.0

        # VU Meter style. "bars" is the original look (draw_vu_bar);
        # "led" is a discrete-segment hardware-style meter
        # (draw_vu_led); "needle" is an analog dial gauge
        # (draw_vu_needle) - all three read the same underlying
        # vu_left/vu_right ballistics (draw_vu_meter), just rendered
        # differently.
        self.vu_style = "led"
        self.vu_segments = 15
        self.vu_height_scale = 1.0
        self.vu_yellow_zone = 0.7
        self.vu_red_zone = 0.9

        # DVD Bounce state. Position/velocity are in the drawing
        # area's own pixel space and only meaningful once it has a
        # real allocation - dvd_tick bails out until then. Starting
        # velocity is arbitrary (not axis-aligned, so it doesn't
        # immediately bounce straight back the way it came); direction
        # only matters until the first wall hit reorients it.
        self.icon_name = DVD_ICON_CHOICES[0][0]
        self.dvd_speed_scale = 1.0
        self.dvd_base_size = float(DVD_BASE_SIZE)
        self.dvd_reactivity = 1.0
        self.dvd_x = 40.0
        self.dvd_y = 30.0
        self.dvd_vx = 140.0
        self.dvd_vy = 95.0
        self.dvd_size = float(DVD_BASE_SIZE)
        self.dvd_level = 0.0
        self.dvd_color = random_bounce_color()
        self.dvd_bg_color = Gdk.RGBA()
        self.dvd_bg_color.parse("#0d0d0d")
        self.dvd_timer = None
        self._icon_cache_key = None
        self._icon_pixbuf = None
        self._dvd_logo_cache = {}
        self._projection_trig = (None, None, 1.0, 0.0, 1.0, 0.0)

        # Beat pulse state (see dvd_tick) - separate from dvd_level's
        # continuous VU-style ballistics.
        self.dvd_beats_enabled = True
        self.dvd_beat_sensitivity = 1.4
        self.dvd_beat_pulse = 0.0
        self.dvd_beat_cooldown = 0.0
        self.dvd_energy_history = deque(maxlen=60)

        # Boing Ball (kinds/boing.py).
        self.init_boing_state()

        # Utah Teapot (kinds/teapot.py).
        self.init_teapot_state()

        self.toolbar_view.add_top_bar(self.header)

        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_hexpand(True)
        self.drawing_area.set_vexpand(True)
        self.drawing_area.set_draw_func(self.on_draw)

        # Overlaid on the drawing area rather than living in the
        # header - same corner/style, and the same "nav-arrow-button"/
        # "nav-arrow-visible" fade-with-the-header behavior, as the
        # main window's on-canvas favorite/queue buttons (window.py).
        content_overlay = Gtk.Overlay()

        # FPS counter (Preferences > Visualizer > Show FPS Counter, one
        # switch for every window): updated by the main window's timer.
        self.fps_label = make_fps_label(margin=6)
        self.fps_label.set_visible(getattr(primary, "show_fps", False))
        content_overlay.add_overlay(self.fps_label)
        keep_below_header(self.fps_label, self.toolbar_view, self.header, 6)

        # GPU drawing (docs/mini-viz-gl-rewrite.md, opt-in for now): the
        # GL canvas draws the visualizer underneath, and drawing_area
        # stays on top for input, the cursor and the text labels - it
        # only redraws when something changes, not per frame.
        self.gl_canvas = None
        self._gl_refresh_pending = False
        self._axes_redraw_pending = False
        if wants_gl(kind):
            self.gl_canvas = MiniGLCanvas(self, self.gl_failed)
            gl_stack = Gtk.Overlay()
            gl_stack.set_child(self.gl_canvas)
            gl_stack.add_overlay(self.drawing_area)
            content_overlay.set_child(gl_stack)
        else:
            content_overlay.set_child(self.drawing_area)

        # Settings button at the right end of the title bar: opens the
        # settings dialog (open_settings_dialog), a bottom sheet on this
        # window or, while it's small, a floating dialog. Its click
        # handler is connected at the end of __init__.
        self.settings_button = Gtk.Button(
            icon_name="applications-system-symbolic",
            tooltip_text="Settings"
        )
        self.header.pack_end(self.settings_button)

        # In the header, same placement as MirrorWindow's own
        # fullscreen button (mirror_window.py) - not an overlay button
        # like Settings, so it fades with the header itself rather
        # than needing its own visibility state.
        self.fullscreen_button = Gtk.Button(
            icon_name="view-fullscreen-symbolic",
            tooltip_text="Toggle Fullscreen",
            action_name="win.toggle-fullscreen"
        )

        # Far left, same as the main window: fullscreen is about the
        # content, kept apart from the window buttons.
        self.header.pack_start(self.fullscreen_button)

        self.toolbar_view.set_content(content_overlay)

        # Settings slide in from the right over the visualizer (always
        self.set_content(self.toolbar_view)

        # Narrow windows: drop the title text (it's what kept the header
        # 240px wide), then the fullscreen button (F11 still works).
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 280px"))
        narrow.add_setter(self.header, "show-title", False)
        self.add_breakpoint(narrow)

        # Then the fullscreen button (F11 still works) and every window
        # button but Close (Settings and Close are on the right-click
        # menu too). The header can't be narrower than its buttons, and
        # the visualizer under it was laid out at the header's width:
        # a 125 px VU meter was drawn 166 px wide, its right side cut
        # off (both Needle dials, the right LED meter, the Close
        # button). Settings + Close fit in 92 px, under AUX_MIN_WIDTH.
        very_narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {NARROW_HEADER_WIDTH}px"))
        very_narrow.add_setter(self.header, "show-title", False)
        very_narrow.add_setter(self.fullscreen_button, "visible", False)
        very_narrow.add_setter(self.header, "decoration-layout", close_only_layout())
        self.add_breakpoint(very_narrow)

        # Drag-to-move from anywhere in the content - scoped to just
        # the drawing area (not content_overlay, its parent) so this
        # gesture's own recognizer never sits in the same
        # ancestor/descendant propagation path as a click landing on
        # the settings button, which is a sibling overlay widget, not
        # a descendant of drawing_area. Originally attached to
        # content_overlay itself, which turned out to make the
        # settings button unclickable in practice, even though a plain
        # GestureDrag "shouldn't" claim a no-movement click in
        # principle - moving it here removes the ambiguity outright
        # rather than relying on gesture-arbitration internals.
        # 3D Waterfall spends its drag gesture on rotating the camera
        # instead (see on_waterfall_drag_update) - the kind here where
        # dragging the canvas has a more useful meaning than moving the
        # window. It can still be moved via its header bar, same as
        # every window's native CSD behavior; it just doesn't get the
        # drag-from-anywhere convenience every other aux window kind
        # has.
        # Utah Teapot works the same way (on_teapot_drag_*).
        if kind in VIEW_KINDS:

            rotate_gesture = Gtk.GestureDrag()
            rotate_gesture.set_button(Gdk.BUTTON_PRIMARY)
            rotate_gesture.connect("drag-begin", getattr(self, f"on_{kind}_drag_begin"))
            rotate_gesture.connect("drag-update", getattr(self, f"on_{kind}_drag_update"))
            rotate_gesture.connect("drag-end", self.on_view_drag_end)
            self.drawing_area.add_controller(rotate_gesture)

            zoom_scroll = Gtk.EventControllerScroll.new(
                Gtk.EventControllerScrollFlags.VERTICAL
            )
            zoom_scroll.connect("scroll", self.on_waterfall_scroll)  # just zoom_view: any view kind
            self.drawing_area.add_controller(zoom_scroll)

        else:

            drag_gesture = Gtk.GestureDrag()
            drag_gesture.set_button(Gdk.BUTTON_PRIMARY)
            drag_gesture.connect("drag-begin", self.on_drag_begin)
            self.drawing_area.add_controller(drag_gesture)

        # Same fullscreen action/icon-sync/Escape-to-exit pattern as
        # MirrorWindow (mirror_window.py).
        fullscreen_action = Gio.SimpleAction.new("toggle-fullscreen", None)
        fullscreen_action.connect("activate", self.toggle_fullscreen)
        self.add_action(fullscreen_action)

        self.connect("notify::fullscreened", self.update_fullscreen_button_icon)

        # Pointer disappears after a moment's stillness in fullscreen.
        self.cursor_hider = FullscreenCursorHider(
            self,
            may_hide=lambda: self.settings_dialog is None,
            on_hide=lambda: self.drawing_area.set_cursor(None),
            on_show=self.update_view_cursor
        )

        escape_controller = Gtk.EventControllerKey()
        escape_controller.connect("key-pressed", self.on_key_pressed)
        self.add_controller(escape_controller)

        # Latest de-interleaved channel samples, as -1..1 floats -
        # replaced wholesale on every push_audio() rather than
        # accumulated, since a draw only ever needs "what's playing
        # right now" (same as the main visualizer's own PCM handling).
        self.left = []
        self.right = []

        # The VU meter's displayed level (and the spectrum's bars)
        # decay a little on every draw rather than snapping straight
        # to each chunk's own peak - plain per-chunk peaks arrive tens
        # of times/sec and would flicker illegibly. Fast attack (jumps
        # up instantly), slow release (falls gradually) - standard
        # VU-meter ballistics.
        self.vu_left = 0.0
        self.vu_right = 0.0
        self.bar_levels = []

        # VU Meter lagging peak-hold caps (Bars/LED styles - Needle
        # has no natural "hold line" the way a real analog dial
        # Shared peak-hold state (lagging caps for VU / Spectrum /
        # Peak Meter). Each kind keeps its own hold values per-channel
        # or per-bar, but the toggle, style, and seconds are unified.
        self.peak_hold = True
        self.peak_hold_style = "line"
        self.vu_hold_left = 0.0
        self.vu_hold_right = 0.0
        self.vu_hold_left_time = 0.0
        self.vu_hold_right_time = 0.0

        self.spectrum_bar_holds = []
        self.spectrum_bar_hold_times = []

        # "Smooth" is a continuous curve through the same per-bar
        # levels (render_spectrum_smooth) instead of discrete
        # rectangles (render_spectrum_bars) - same underlying data
        # either way, just a different render function selected at
        # draw time (on_draw).
        self.spectrum_style = "led"
        self.spectrum_gradient_direction = "vertical"
        self.spectrum_led_segments = 28
        self.spectrum_height_scale = 1.0
        self.spectrum_yellow_zone = 0.7
        self.spectrum_red_zone = 0.9

        # Peak Meter state - deliberately separate from vu_left/right
        # above rather than reusing them: a peak meter tracks the true
        # instantaneous sample peak (raw abs(), no VU_GAIN) rather than
        # RMS, and adds its own peak-hold indicator (a marker that
        # jumps to a new peak instantly, then lingers for
        # peak_hold_seconds before falling back down at
        # peak_hold_fall_rate) - a real second reading, not just a
        # different skin on the VU Meter (see draw_peak_meter).
        self.peak_left = 0.0
        self.peak_right = 0.0
        self.peak_hold_left = 0.0
        self.peak_hold_right = 0.0
        self.peak_hold_left_time = 0.0
        self.peak_hold_right_time = 0.0
        self.peak_hold_seconds = 1.5
        self.peak_hold_fall_rate = 0.6
        # Off by default - canvas_foreground_rgba(1.0) (theme-reactive
        # near-black/near-white) is the existing default look for the
        # hold marker on VU Meter/Peak Meter/Spectrum, unchanged unless
        # the user opts into a fixed custom color instead.
        self.peak_hold_color_mode = "auto"
        # Peak Color default: reuse the meter's own segment color (the
        # pre-migration "automatic" look) unless the user opts into a
        # fixed white/custom/main color instead.
        self.peak_hold_tint = "meter"
        self.peak_line_thickness = 1.0
        self.vu_led_thickness = 1.0
        self.spectrum_led_thickness = 1.0
        self.peak_hold_color = Gdk.RGBA()
        self.peak_hold_color.parse("#ff3333")

        # Rolling mono buffer feeding the spectrum FFT - audio chunks
        # arrive at whatever size GStreamer hands over (see
        # window.py's on_audio_sample), not necessarily FFT_SIZE, so
        # this keeps the most recent FFT_SIZE samples across calls
        # rather than requiring one chunk to be exactly that long.
        # A deque(maxlen=...) rather than a re-sliced list: extend()
        # drops the oldest on its own, no 2048-element copy per chunk
        # per window (see docs/mini-viz-cpu-efficiency.md).
        self.spectrum_buffer = deque(maxlen=FFT_SIZE)

        # Spectrogram-only: one entry per column already drawn (each a
        # list of per-bar levels), oldest first - newest column is
        # appended at the right edge and drawn there, scrolling left
        # as older ones fall off (see draw_spectrogram).
        self.spectrogram_columns = deque(maxlen=SPECTROGRAM_COLUMNS)
        # Cached image for render_spectrogram - see update_spectrogram_image.
        self.spectrogram_append_count = 0
        self.spectrogram_image = None
        self.spectrogram_image_key = None
        self.spectrogram_image_appends = 0
        self.spectrogram_pixel_table_cache = None
        self.last_spectrogram_frame_time = 0.0

        # 3D Waterfall - waterfall_rows holds one list of per-bin levels
        # per row, oldest first. waterfall_surface/waterfall_dirty are
        # the Cairo render cache (see draw_waterfall): projecting and
        # sorting every quad only re-runs on a new row, a camera move
        # or a setting change. Angles default to a 3/4 oblique view.
        self.waterfall_rows = deque(maxlen=WATERFALL_ROWS)
        self.waterfall_append_count = 0
        self.last_waterfall_frame_time = 0.0
        self.waterfall_azimuth = math.radians(35)
        self.waterfall_elevation = math.radians(55)
        self.waterfall_rotate_start = (
            self.waterfall_azimuth, self.waterfall_elevation
        )
        self.waterfall_surface = None
        self.waterfall_dirty = True
        # Color-only changes (a Match palette update) don't force an
        # immediate re-render: they mark the colors stale, picked up at
        # most once per WATERFALL_FRAME_INTERVAL (see
        # apply_effective_colors, docs/mini-viz-cpu-efficiency.md).
        self.waterfall_colors_stale = False
        self.waterfall_render_time = 0.0
        self.waterfall_color_lo = Gdk.RGBA()
        self.waterfall_color_lo.parse("#000000")
        self.waterfall_color_hi = Gdk.RGBA()
        self.waterfall_color_hi.parse("#ff3300")
        self.waterfall_palette = "rainbow"
        self.waterfall_color_ceiling = 1.0
        self.waterfall_textured = True

        # How much magnitude also lifts each grid point in Z, on top
        # of the per-cell coloring - 0 keeps the original perfectly
        # flat surface; >0 turns it into a genuine height-mapped mesh
        # that keeps the per-cell color/texture.
        self.waterfall_height_scale = 0.5
        self.waterfall_zoom = 1.0
        self.waterfall_show_axes = False

        # Oscilloscope-only rolling buffers (see push_audio/
        # draw_oscilloscope) - unlike self.left/self.right (replaced
        # wholesale every push_audio, "what's playing right now"),
        # these accumulate across calls so a trigger point can be
        # searched for with a full time-base window of samples after
        # it, regardless of how small a given audio chunk is.
        self.scope_left = deque(maxlen=SCOPE_BUFFER_SAMPLES)
        self.scope_right = deque(maxlen=SCOPE_BUFFER_SAMPLES)
        self.scope_time_base = SCOPE_DEFAULT_TIME_BASE
        self.scope_trigger = True
        self.scope_gradient_direction = "lengthwise"

        # Vector Scope (goniometer) - vector_surface is an offscreen
        # Cairo ImageSurface accumulating a fading trail across frames
        # (see draw_vector_scope), not something GTK's own draw_func
        # gives for free (each on_draw call gets a fresh render target
        # with no memory of the previous frame's pixels) - recreated
        # lazily whenever the drawing area's own size changes.
        # vector_persistence is how much of the previous frame's trail
        # survives each new one (same "higher = slower decay" meaning
        # as the Decay setting elsewhere in this file).
        self.vector_surface = None
        self.vector_persistence = 0.90
        self.vector_dot_size = 2.0

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.mouse_move)
        self.add_controller(motion)

        header_motion = Gtk.EventControllerMotion()
        header_motion.connect("enter", self.toolbar_enter)
        header_motion.connect("leave", self.toolbar_leave)
        self.header.add_controller(header_motion)

        self.connect("close-request", self.on_close_request)

        if self.kind == "dvd":
            self.dvd_timer = GLib.timeout_add(
                self.tick_interval_ms(), self.dvd_tick
            )
        elif self.kind == "boing":
            self.start_boing_timer()
        elif self.kind == "teapot":
            self.start_teapot_timer()


        # Built here, not up near settings_button's own construction -
        # see the comment there for why (every kind's state needs to
        # exist first, and this is the first point in __init__ where
        # that's guaranteed).
        self.default_settings = {
            name: encode_setting(getattr(self, name))
            for name in SAVED_SETTINGS if hasattr(self, name)
        }
        self.load_saved_settings()

        self.setup_extra_controls()

        # Size changes are saved too (not while maximized/fullscreen).
        self.connect("notify::default-width", self.schedule_save)
        self.connect("notify::default-width", self.on_size_check_dialog)
        self.connect("notify::default-height", self.on_size_check_dialog)

        # X-Y / Vector Scope: Maintain Aspect Ratio also keeps the
        # window square - snapped once a resize settles, since GNOME
        # doesn't let apps constrain the shape while it's being dragged.
        self.square_timer = None
        self.last_square_side = None
        if self.kind in ("xy", "vectorscope"):
            self.connect("notify::default-width", self.schedule_square_snap)
            self.connect("notify::default-height", self.schedule_square_snap)
            self.connect("notify::fullscreened", self.schedule_square_snap)
        self.connect("notify::default-height", self.schedule_save)
        self.settings_button.connect("clicked", self.on_settings_button_clicked)

    # Builds every control for this kind as a plain list of
    # [Label, control...] row boxes (or bare buttons);
    # build_settings_page turns those into libadwaita rows.
    def build_settings_controls(self):
        """Legacy manual settings builder — replaced by declarative system.

        The new renderer in mini_visualizer_base.py builds directly from
        kind_settings.py descriptors, so this method is never used for
        its widgets. It returns an empty box so old callers don't break.
        """
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        return box






    def settings_changed(self, *args):

        # Debounce the expensive surface dirty flags so rapid slider
        # drags don't rebuild the 3D cache on every single value change.
        dirty_timer = getattr(self, "_dirty_timer", None)
        if dirty_timer is not None:
            GLib.source_remove(dirty_timer)
            self._dirty_timer = None

        self.update_row_sensitivity()
        self.drawing_area.queue_draw()
        self.schedule_save()

        def _apply_dirty():
            self.waterfall_dirty = True
            self.vector_surface = None
            self.spectrogram_image_key = None
            self._dirty_timer = None
            self.drawing_area.queue_draw()
            return False

        self._dirty_timer = GLib.timeout_add(150, _apply_dirty)

    def update_row_sensitivity(self):
        """Show only the rows that apply to the current choices."""

        # ── New declarative progressive disclosure ───────────────────────
        from melange.kind_settings import KIND_REGISTRY
        from melange.mini_viz_settings import update_row_sensitivity as _update
        if self.kind in KIND_REGISTRY:
            _update(self, KIND_REGISTRY[self.kind]())
            return

        # ── Legacy fallback (should never be reached) ────────────────────
        rows = self.settings_rows

        def visible(title, value):
            if title in rows:
                rows[title].set_visible(value)

        palette = getattr(self, f"{self.kind}_palette", None)

        if palette is not None:
            gradient_shown, gradient = True, palette
        else:
            gradient_shown, gradient = self.color_style == "gradient", self.line_gradient

        needle = self.kind == "vu" and self.vu_style == "needle"

        visible("Color", self.color_style == "solid" or (self.color_style == "classic" and needle))
        visible("Gradient", gradient_shown)
        visible("Low Color", gradient_shown and gradient == "gradient")
        visible("High Color", gradient_shown and gradient == "gradient")
        visible("Reverse", gradient_shown)
        visible("Gradient Direction", gradient_shown)
        visible("Background Color", self.background_mode == "custom")

        if "Peak Hold Color" in rows:
            for widget in self.iter_widgets(rows["Peak Hold Color"]):
                if isinstance(widget, Gtk.ColorDialogButton):
                    widget.set_visible(self.peak_hold_color_mode == "custom")

        if "Rotate Speed" in rows:
            rows["Rotate Speed"].set_sensitive(getattr(self, f"{self.kind}_auto_rotate", True))


    def frame_rate_changed(self):

        if self.dvd_timer:
            GLib.source_remove(self.dvd_timer)
            self.dvd_timer = GLib.timeout_add(self.tick_interval_ms(), self.dvd_tick)
        if self.boing_timer:
            self.start_boing_timer()
        if self.teapot_timer:
            self.start_teapot_timer()

    def background_changed(self):

        # Transparent needs the window itself to stop painting the theme
        # background (same class as Transparency Mode, style.css).
        if self.background_mode == "transparent":
            self.add_css_class("transparency-active")
        else:
            self.remove_css_class("transparency-active")

    def frequency_range_changed(self):

        self.freq_max = max(self.freq_max, self.freq_min * 2)
        self.waterfall_rows.clear()
        self.spectrogram_columns.clear()

    def apply_compact_mode(self):

        # Keep the right-click menu's checkmark in step with the switch.
        action = getattr(self, "compact_action", None)
        if action is not None and action.get_state().get_boolean() != self.compact_mode:
            action.set_state(GLib.Variant("b", self.compact_mode))

        handle = getattr(self, "move_handle", None)
        if handle is not None:
            handle.set_visible(self.compact_mode and not self.is_fullscreen())

        if self.compact_mode:
            if self.hide_timer:
                GLib.source_remove(self.hide_timer)
                self.hide_timer = None
            self.toolbar_view.set_reveal_top_bars(False)
        else:
            self.toolbar_view.set_reveal_top_bars(True)

    def reset_to_defaults(self):

        # Cancel any pending dirty timer so it doesn't clobber fresh reset
        if hasattr(self, "_dirty_timer") and self._dirty_timer:
            GLib.source_remove(self._dirty_timer)
            self._dirty_timer = None

        # Clear background sync state
        self._bg_sync_active = False
        self._bg_sync_original = None

        for name, value in self.default_settings.items():
            decoded = decode_setting(value, getattr(self, name))
            if decoded is not None:
                setattr(self, name, decoded)

        self._color_mode_override = None

        self._icon_cache_key = None
        
        # Clear runtime audio / buffer state
        self.vu_left = 0.0
        self.vu_right = 0.0
        self.peak_left = 0.0
        self.peak_right = 0.0
        self.bar_levels = []
        self.spectrum_buffer = deque(maxlen=FFT_SIZE)
        # Bounded deques (see __init__); .clear() keeps the maxlen cap
        # rather than swapping in an unbounded plain list.
        self.spectrogram_columns.clear()
        self.waterfall_rows.clear()
        self.vector_surface = None
        
        self.reset_to_current_controls()
        self.background_changed()
        self.frame_rate_changed()
        self.apply_compact_mode()
        self.frequency_range_changed()
        self.settings_changed()

    # --- 3D views ------------------------------------------------------------

    def setup_extra_controls(self):

        # Compact Mode has no title bar, and the 3D kinds use left-drag
        # to rotate - so a grip along the top edge moves the window
        # (Gtk.WindowHandle: the same native move as a title bar).
        self.move_handle = Gtk.WindowHandle(valign=Gtk.Align.START)
        self.move_handle.add_css_class("compact-handle")
        self.move_handle.set_size_request(-1, 22)
        self.move_handle.set_tooltip_text("Drag to move")
        self.move_handle.set_cursor_from_name("grab")
        grip = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        grip.add_css_class("compact-grip")
        self.move_handle.set_child(grip)
        self.toolbar_view.get_content().add_overlay(self.move_handle)
        self.connect("notify::fullscreened", lambda *args: self.apply_compact_mode())

        self.background_changed()
        self.apply_compact_mode()
        self.update_row_sensitivity()

        # Right-click menu (the way in when Compact Mode hides the title
        # bar), and middle-drag moves the window for every kind - the 3D
        # ones use left-drag to rotate.
        menu_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        menu_click.connect("pressed", self.on_context_menu_pressed)
        self.drawing_area.add_controller(menu_click)

        move_drag = Gtk.GestureDrag(button=Gdk.BUTTON_MIDDLE)
        move_drag.connect("drag-begin", self.on_drag_begin)
        self.drawing_area.add_controller(move_drag)

        show_settings = Gio.SimpleAction.new("show-settings", None)
        show_settings.connect("activate", lambda *args: self.open_settings_dialog())
        self.add_action(show_settings)

        compact = Gio.SimpleAction.new_stateful(
            "compact-mode", None, GLib.Variant("b", self.compact_mode)
        )

        def compact_changed(action, value):
            action.set_state(value)
            self.compact_mode = value.get_boolean()
            self.reset_to_current_controls()
            self.apply_compact_mode()
            self.schedule_save()

        compact.connect("change-state", compact_changed)
        self.add_action(compact)
        self.compact_action = compact

        center = Gio.SimpleAction.new("center-view", None)
        center.connect("activate", lambda *args: self.center_view())
        self.add_action(center)

        reset_view = Gio.SimpleAction.new("reset-view", None)
        reset_view.connect("activate", lambda *args: self.reset_view())
        self.add_action(reset_view)

        if self.kind not in VIEW_KINDS:
            return

        double_click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        double_click.connect(
            "pressed", lambda gesture, n, x, y: self.reset_view() if n == 2 else None
        )
        self.drawing_area.add_controller(double_click)
        self.update_view_cursor()

        # How to move the view, shown once per kind over the canvas.
        if not self.view_hint_shown:
            hint = Gtk.Label(label=VIEW_HINT, wrap=True, justify=Gtk.Justification.CENTER)
            hint.add_css_class("osd")
            hint.add_css_class("view-hint")
            hint.set_halign(Gtk.Align.CENTER)
            hint.set_valign(Gtk.Align.END)
            hint.set_margin_bottom(16)
            hint.set_margin_start(12)
            hint.set_margin_end(12)
            hint.set_can_target(False)
            self.toolbar_view.get_content().add_overlay(hint)
            self.view_hint_shown = True
            self.schedule_save()

            def remove_hint():
                hint.set_visible(False)
                return False

            GLib.timeout_add_seconds(6, remove_hint)

    def on_size_check_dialog(self, *args):

        # Resizing fires this many times per drag; one switch at a time.
        if self.settings_dialog is None or getattr(self, "_settings_dialog_reopen", False):
            return

        large_enough = not self.settings_dialog_should_float()
        floating = getattr(self, "_settings_dialog_floating", False)

        # Grown large enough: attach the dialog to the mini viz; shrunk
        # too small: pop it out to float freely. open_settings_dialog
        # picks the mode from the size. Reopen only once the old dialog
        # has finished closing (on_settings_dialog_closed): rebuilding
        # straight after close() replaced settings_rows - the last
        # Python refs to the old page's rows - while a floating dialog
        # was still mid-close, and segfaulted (settings_dialog.py).
        if floating == large_enough:
            self._settings_dialog_reopen = True
            self.settings_dialog.close()

    def reopen_settings_dialog(self):

        if self.settings_dialog is None and self.get_mapped():
            self.open_settings_dialog()

        return False

    def on_settings_button_clicked(self, button):

        if self.settings_dialog is not None:
            self.settings_dialog.close()
        else:
            self.open_settings_dialog()

    def on_context_menu_pressed(self, gesture, n_press, x, y):

        menu = Gio.Menu()
        menu.append("Settings", "win.show-settings")
        menu.append("Compact Mode", "win.compact-mode")
        menu.append("Fullscreen", "win.toggle-fullscreen")

        if self.kind in VIEW_KINDS:
            menu.append("Center View", "win.center-view")
            menu.append("Reset View", "win.reset-view")

        menu.append("Close", "window.close")

        if self.context_menu is not None:
            self.context_menu.unparent()

        self.context_menu = Gtk.PopoverMenu.new_from_model(menu)
        self.context_menu.set_parent(self.drawing_area)
        self.context_menu.set_has_arrow(False)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        self.context_menu.set_pointing_to(rect)
        self.context_menu.popup()

    # --- remembered settings ---------------------------------------------

    def load_saved_settings(self):

        saved = saved_kind_settings(self.kind)
        valid_icons = {key for key, _ in DVD_ICON_CHOICES}

        for name in SAVED_SETTINGS:
            if name not in saved or not hasattr(self, name):
                continue

            value = decode_setting(saved[name], getattr(self, name))

            if value is None:
                continue

            if name == "icon_name" and value not in valid_icons:
                continue

            setattr(self, name, value)

        # Migrate the old single Zoom slider to separate X/Y scales.
        if (
            "scope_zoom" in saved
            and "scope_scale_x" not in saved
            and "scope_scale_y" not in saved
        ):
            self.scope_scale_x = saved["scope_zoom"]
            self.scope_scale_y = saved["scope_zoom"]

        self._icon_cache_key = None

        # Before Style + Gradient + the Match slider, one "Color Mode"
        # held all of it (and heatmap Palettes offered Main Visualizer).
        old_mode = saved.get("color_mode")
        if isinstance(old_mode, str) and "color_style" not in saved:
            if old_mode in ("solid", "classic"):
                self.color_style = old_mode
            elif old_mode == "main-solid":
                self.color_style, self.color_sync = "solid", 1.0
            elif old_mode == "main":
                self.color_style, self.color_sync = "gradient", 1.0
            elif old_mode in PALETTE_STOPS or old_mode == "rainbow":
                self.color_style, self.line_gradient = "gradient", old_mode

        palette_name = f"{self.kind}_palette"
        if saved.get(palette_name) == "main":
            setattr(self, palette_name, "rainbow")
            self.color_sync = 1.0

        # Legacy per-kind peak-hold toggles migrated to unified names.
        if "peak_hold" not in saved:
            if "vu_peak_hold" in saved:
                self.peak_hold = decode_setting(saved["vu_peak_hold"], True)
            elif "spectrum_peak_hold" in saved:
                self.peak_hold = decode_setting(saved["spectrum_peak_hold"], True)
        if "peak_hold_style" not in saved:
            if "vu_peak_hold_style" in saved:
                self.peak_hold_style = decode_setting(saved["vu_peak_hold_style"], "line")
            elif "spectrum_peak_hold_style" in saved:
                self.peak_hold_style = decode_setting(saved["spectrum_peak_hold_style"], "line")

        # Peak Hold Color used to be an on/off "custom" switch.
        if saved.get("peak_hold_color_custom") is True and "peak_hold_color_mode" not in saved:
            self.peak_hold_color_mode = "custom"

        # Peak Hold was reworked to a single "Peak Color" choice; migrate
        # the old two-control values so nothing stays stuck on a dead key.
        old_mode = saved.get("peak_hold_color_mode")
        if self.peak_hold_tint in ("brighter", "same", "dimmer"):
            self.peak_hold_tint = {"custom": "custom", "main": "main"}.get(old_mode, "meter")
        elif "peak_hold_tint" not in saved and old_mode in ("custom", "main"):
            self.peak_hold_tint = old_mode

        # Background used to offer Match Theme / Black / Frosted too
        # (Black maps to the new explicit Dark option; Frosted was built
        # on the main visualizer, so it maps there).
        if self.background_mode == "black":
            self.background_mode = "dark"
        elif self.background_mode == "frosted":
            self.background_mode = "main"
        elif self.background_mode == "main-adaptive":
            self.background_mode = "main"
        elif self.background_mode not in ("custom", "main", "system", "transparent", "light", "dark"):
            r, g, b = self.theme_background_rgb()
            self.background_mode = "custom"
            self.background_color.red, self.background_color.green, self.background_color.blue = r, g, b
            self.background_color.alpha = 1.0

        # DVD Bounce had its own Background Color before the shared one.
        if self.kind == "dvd" and "background_mode" not in saved and "dvd_bg_color" in saved:
            color = decode_setting(saved["dvd_bg_color"], self.background_color)
            if color is not None:
                self.background_mode = "custom"
                self.background_color = color

    def on_decay_changed(self, scale):

        self.decay = scale.get_value()

    SQUARE_SNAP_DELAY_MS = 400

    def on_labels_changed(self, switch, param):

        self.show_labels = switch.get_active()
        self.drawing_area.queue_draw()

    def on_mirror_changed(self, switch, param):

        self.mirror_reflection = switch.get_active()
        self.drawing_area.queue_draw()


    def push_audio(self, left, right, shared_magnitudes=None, mono=None):

        if self.gain != 1.0:
            gain = self.gain
            left = [sample * gain for sample in left]
            right = [sample * gain for sample in right]
            # The forwarder's pre-mixed mono was computed from the
            # *un-gained* signal - not valid for this window any more.
            mono = None

        self.left = left
        self.right = right

        if self.kind in SPECTRAL_AUX_KINDS:

            # Reuse the forwarder's mono mix (window.py already built
            # it for the shared FFT) instead of re-mixing L/R per
            # window per chunk; the private buffer remains the
            # fallback for gain != 1.0, where the mix differs.
            self.spectrum_buffer.extend(
                mono if mono is not None
                else [(l + r) / 2.0 for l, r in zip(left, right)]
            )

            # When the forwarder already computed magnitudes and our
            # gain hasn't altered the signal, we can reuse them.
            if self.gain == 1.0 and shared_magnitudes is not None:
                self._shared_magnitudes = shared_magnitudes
            else:
                self._shared_magnitudes = None

        if self.kind == "oscilloscope":
            self.scope_left.extend(left)
            self.scope_right.extend(right)

        # Utah Teapot's beats: once per chunk, picked up by its tick.
        if self.kind == "teapot":
            self.teapot_hear(left, right)

        # DVD Bounce moves only on its own timer (dvd_tick), which
        # redraws it: a redraw per audio chunk on top showed nothing new.
        if self.kind in ("dvd", "boing", "teapot"):
            return

        if self.frame_rate_cap:
            now = time.monotonic()
            if now - self.last_draw_queued < 1.0 / self.frame_rate_cap:
                return
            self.last_draw_queued = now

        self.queue_frame()

    def queue_frame(self):
        """Redraw the visualizer for new audio: only the GL canvas when
        it's drawing, so the labels layer isn't re-rendered per frame."""

        if self.gl_canvas is not None:
            self.gl_canvas.queue_render()
        else:
            self.drawing_area.queue_draw()

    def gl_failed(self):
        """GL couldn't start: draw with Cairo instead, as before."""

        if getattr(self, "gl_canvas", None) is not None:
            self.gl_canvas.set_visible(False)
            self.gl_canvas = None
            self.drawing_area.queue_draw()
        return False

    def on_draw(self, area, cr, width, height):

        if self.gl_canvas is None:
            self.draw_with_colors(area, cr, width, height)
            return

        # Something changed (a setting, the theme, the size): the labels
        # are drawn here, the visualizer itself by the GL canvas.
        if self.kind == "waterfall":
            if self.waterfall_show_axes:
                cx, cy, scale = self.fit_3d_view(
                    width, height, self.waterfall_height_scale,
                    self.waterfall_azimuth, self.waterfall_elevation, self.waterfall_zoom
                )
                self.draw_3d_axes(
                    cr, cx, cy, scale,
                    self.waterfall_azimuth, self.waterfall_elevation,
                    z_length=self.waterfall_height_scale, z_label="Level"
                )
        elif self.kind == "vectorscope":
            if self.show_labels:
                if self.maintain_aspect_ratio:
                    side = min(width, height)
                    cr.translate((width - side) / 2, (height - side) / 2)
                    width = height = side
                cx, cy = width / 2, height / 2
                self.draw_text_label(cr, cx - 4, 14, "M")
                self.draw_text_label(cr, width - 16, cy + 4, "S")
                self.draw_text_label(cr, cx - 24, height - 6, f"Corr {self.stereo_correlation():+.2f}")
        elif self.kind == "xy":
            if self.show_labels:
                if self.maintain_aspect_ratio:
                    side = min(width, height)
                    cr.translate((width - side) / 2, (height - side) / 2)
                    width = height = side
                cx, cy = width / 2, height / 2
                if self.xy_goniometer:
                    self.draw_text_label(cr, width - 34, cy + 4, "Side")
                    self.draw_text_label(cr, cx - 10, 14, "Mid")
                else:
                    self.draw_text_label(cr, width - 16, cy + 4, "L")
                    self.draw_text_label(cr, cx - 4, 14, "R")
        elif self.kind == "oscilloscope":
            if self.show_labels:
                margin = 10
                cell_height = (height - margin * 3) / 2
                self.draw_text_label(cr, margin + 4, margin + cell_height - 4, "L")
                self.draw_text_label(cr, margin + 4, margin * 2 + cell_height * 2 - 4, "R")
        elif self.show_labels:
            label_height = height * 0.7 if self.mirror_reflection else height
            self.draw_frequency_labels(cr, width, label_height)

        # The GL side asked for this (the view turned): it's already
        # drawn.
        if self._axes_redraw_pending:
            self._axes_redraw_pending = False
            return

        # Redraw the GL side too, but after this paint: queueing it from
        # inside a draw function stalls the window's frame clock (~1
        # frame a second, measured headless).
        if not self._gl_refresh_pending:
            self._gl_refresh_pending = True
            GLib.idle_add(self._refresh_gl_canvas)

    def queue_axes_redraw(self):
        """The GL canvas turned the view (auto-rotate): redraw the axes
        layer, outside the GL render, without a GL refresh back."""

        if not self._axes_redraw_pending:
            self._axes_redraw_pending = True
            GLib.idle_add(self._redraw_axes)

    def _redraw_axes(self):

        # The window may have closed (and been cleared) since.
        area = getattr(self, "drawing_area", None)
        if area is not None:
            area.queue_draw()
        return False

    def _refresh_gl_canvas(self):

        self._gl_refresh_pending = False
        # The window may have closed (and been cleared) since.
        canvas = getattr(self, "gl_canvas", None)
        if canvas is not None:
            canvas.queue_render()
        return False


    def current_magnitudes(self):
        """Return precomputed magnitudes when the forwarder provided
        them and our gain hasn't altered the signal, otherwise compute
        locally from ``self.spectrum_buffer``."""
        shared = getattr(self, "_shared_magnitudes", None)
        if shared is not None:
            return shared.magnitudes() if isinstance(shared, SharedSpectrum) else shared
        return spectrum_magnitudes(self.spectrum_buffer)


    def apply_effective_colors(self):

        saved = {}
        signatures = []

        if self.color_mode not in ("solid", "classic"):
            saved["color_mode"] = self.color_mode
            self.color_mode, signature = self.effective_palette(
                "mode", self.color_mode, self.line_color_lo, self.line_color_hi
            )
            signatures.append(signature)

        palette_name = f"{self.kind}_palette"

        if hasattr(self, palette_name):
            saved[palette_name] = getattr(self, palette_name)
            key, signature = self.effective_palette(
                "palette", saved[palette_name],
                getattr(self, f"{self.kind}_color_lo"), getattr(self, f"{self.kind}_color_hi")
            )
            setattr(self, palette_name, key)
            signatures.append(signature)

        if self.color_sync > 0:
            dominant = MAIN_DOMINANT[0]

            def blended(color):
                rgb = self.sync_blend((color.red, color.green, color.blue), dominant)
                result = Gdk.RGBA()
                result.red, result.green, result.blue, result.alpha = (*rgb, color.alpha)
                return result

            saved["color"] = self.color
            self.color = blended(self.color)
            saved["dvd_color"] = self.dvd_color
            self.dvd_color = blended(self.dvd_color)
            saved["teapot_color"] = self.teapot_color
            self.teapot_color = blended(self.teapot_color)
            signatures.append(("solid", round(self.color_sync, 3), MAIN_PALETTE_VERSION[0]))

        signature = tuple(signatures)

        # 3D surfaces are cached - a *color* change alone doesn't
        # force an immediate full re-render any more. It marks the
        # colors stale instead; draw_waterfall re-renders
        # on its own row cadence (every WATERFALL_FRAME_
        # INTERVAL) and pick the new colors up there, at most. Match
        # plus a fast Color Sampling Rate used to re-render the whole
        # surface on every palette update - up to 20x/s at the 0.05s
        # setting, ~38% of a core on Waterfall (see
        # docs/mini-viz-cpu-efficiency.md). Geometry-changing dirty
        # flags (new row, rotation, zoom, resize) still render
        # straight away via waterfall_dirty.
        if signature != self.color_signature:
            self.waterfall_colors_stale = True

        self.color_signature = signature

        return saved

    def draw_kind(self, area, cr, width, height):

        if self.kind == "vu":
            self.draw_vu_meter(cr, width, height)
        elif self.kind == "peak":
            self.draw_peak_meter(cr, width, height)
        elif self.kind == "spectrum":
            self.update_spectrum_levels()
            if self.spectrum_style == "smooth":
                spectrum_render_func = self.render_spectrum_smooth
            elif self.spectrum_style == "led":
                spectrum_render_func = self.render_spectrum_led
            else:
                spectrum_render_func = self.render_spectrum_bars
            self.render_with_optional_mirror(cr, width, height, spectrum_render_func)
        elif self.kind == "spectrogram":
            self.update_spectrogram_columns()
            self.render_with_optional_mirror(cr, width, height, self.render_spectrogram)
        elif self.kind == "dvd":
            self.draw_dvd_bounce(cr, width, height)
        elif self.kind == "boing":
            self.draw_boing(cr, width, height)
        elif self.kind == "teapot":
            self.draw_teapot(cr, width, height)
        elif self.kind == "oscilloscope":
            self.draw_oscilloscope(cr, width, height)
        elif self.kind == "vectorscope":
            self.draw_vector_scope(cr, width, height)
        elif self.kind == "waterfall":
            self.draw_waterfall(cr, width, height)
        else:
            self.draw_xy_scope(cr, width, height)

    def render_with_optional_mirror(self, cr, width, height, render_func):

        self.paint_background(cr)

        if not self.mirror_reflection:
            render_func(cr, width, height)

            if self.show_labels:
                self.draw_frequency_labels(cr, width, height)

            return

        # A faded, vertically-flipped copy of the same content drawn
        # again into the bottom portion of the window - the classic
        # media-player-visualizer "reflection" look. render_func runs
        # once, into an offscreen group; that one pattern is painted
        # as-is for the main area and again through a flipping pattern
        # matrix + fade mask for the reflection. (It used to call
        # render_func twice - the whole spectrum/spectrogram cost,
        # doubled, whenever the reflection was on.)
        main_height = height * 0.7
        reflection_height = height - main_height

        cr.push_group()
        render_func(cr, width, main_height)
        pattern = cr.pop_group()

        cr.save()
        cr.rectangle(0, 0, width, main_height)
        cr.clip()
        cr.set_source(pattern)
        cr.paint()
        cr.restore()

        # The pattern matrix maps user space to pattern space: y ->
        # 2 * main_height - y mirrors render_func's [0, main_height]
        # about the seam, so main_height (its bottom edge) lands on the
        # seam and 0 (its top edge) furthest away - the orientation a
        # real reflection in water has.
        pattern.set_matrix(cairo.Matrix(1, 0, 0, -1, 0, main_height * 2))

        cr.save()
        cr.rectangle(0, main_height, width, reflection_height)
        cr.clip()
        cr.set_source(pattern)

        gradient = cairo.LinearGradient(0, main_height, 0, height)
        gradient.add_color_stop_rgba(0, 1, 1, 1, 0.4)
        gradient.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        cr.mask(gradient)
        cr.restore()

        if self.show_labels:
            self.draw_frequency_labels(cr, width, main_height)


    def on_key_pressed(self, controller, keyval, keycode, state):

        if self.kind in VIEW_KINDS:
            step = math.radians(5)
            moves = {
                Gdk.KEY_Left: (step, 0), Gdk.KEY_Right: (-step, 0),
                Gdk.KEY_Up: (0, step), Gdk.KEY_Down: (0, -step),
            }
            if keyval in moves:
                if state & Gdk.ModifierType.SHIFT_MASK:
                    pan_x, pan_y = self.view_pan()
                    step_pan = {
                        Gdk.KEY_Left: (-0.05, 0), Gdk.KEY_Right: (0.05, 0),
                        Gdk.KEY_Up: (0, -0.05), Gdk.KEY_Down: (0, 0.05),
                    }[keyval]
                    self.set_view_pan(pan_x + step_pan[0], pan_y + step_pan[1])
                else:
                    self.rotate_view(*moves[keyval])
                return True
            if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.zoom_view(1.1)
                return True
            if keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.zoom_view(1 / 1.1)
                return True
            if keyval in (Gdk.KEY_Home, Gdk.KEY_0, Gdk.KEY_KP_0):
                self.reset_view()
                return True

        if keyval == Gdk.KEY_Escape and self.is_fullscreen():
            self.unfullscreen()
            return True

        return False

    def on_close_request(self, window):

        if getattr(self, "square_timer", None) is not None:
            GLib.source_remove(self.square_timer)
            self.square_timer = None

        if getattr(self, "_dirty_timer", None) is not None:
            GLib.source_remove(self._dirty_timer)
            self._dirty_timer = None

        for key in list(self.effective_signatures):
            PALETTE_STOPS.pop(key, None)
            _PALETTE_LUTS.pop(key, None)
        self.effective_signatures.clear()

        if self.settings_dialog is not None:
            settings_dialog, self.settings_dialog = self.settings_dialog, None
            settings_dialog.close()

        if self.context_menu is not None:
            self.context_menu.unparent()
            self.context_menu = None

        self.save_settings()
        self.cursor_hider.stop()

        if self.hide_timer:
            GLib.source_remove(self.hide_timer)
            self.hide_timer = None

        if self.dvd_timer:
            GLib.source_remove(self.dvd_timer)
            self.dvd_timer = None
        self.stop_boing_timer()
        self.stop_teapot_timer()

        # Release heavy Cairo surfaces and caches immediately.
        self.vector_surface = None
        self.spectrogram_image = None
        self.spectrogram_image_key = None
        self.waterfall_surface = None
        self._icon_cache_key = None
        self._icon_pixbuf = None
        self._dvd_logo_cache.clear()

        # Detach gesture controllers from child widgets so their
        # callbacks (bound to this window) are released before teardown.
        for widget in (self.drawing_area, self.header):
            if widget is not None:
                for controller in list(widget.observe_controllers()):
                    widget.remove_controller(controller)

        self.primary.aux_window_closed(self.kind)

        # Same deferred-destroy workaround as MirrorWindow.on_close_request
        # (mirror_window.py) - returning True alone left the window
        # alive there too. Default priority, not idle: with several aux
        # windows redrawing, the main loop can stay busy enough that a
        # plain idle callback never runs - the closed window (and all
        # its buffers) then just sat in memory forever.
        GLib.idle_add(
            self.destroy_and_dispose,
            priority=GLib.PRIORITY_DEFAULT
        )

        return True

