# mirror_window.py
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

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from melange.cursor_hider import FullscreenCursorHider
from gi.repository import Gtk, Adw, Gdk, Gio, GLib


class MirrorWindow(Adw.ApplicationWindow):

    # A true pixel mirror of the primary window's visualizer (the
    # projectM GLArea, see primary.visualizer_widget()) - not a second
    # renderer instance. Gtk.WidgetPaintable tracks a live GTK widget
    # and can be displayed anywhere else via Gtk.Picture, GPU-composited
    # by GTK itself, with no frame capture/streaming code and no
    # audio/preset-sync to keep correct - a mirror costs one extra GTK
    # window and a Picture widget. Gtk.Picture doesn't forward input
    # back to the source widget, so the mirror is purely visual; the
    # nav arrows etc. are separate overlays on the main window and
    # don't appear here.
    def __init__(self, primary, mirror_number, **kwargs):

        super().__init__(
            application=primary.get_application(),
            **kwargs
        )

        self.primary = primary
        self.mirror_number = mirror_number
        self.hide_timer = None

        # Independent per-mirror toggle, not synced with the primary
        # window's own Transparency Mode - a mirror is often projected
        # to a second monitor/TV for an audience, where fading it to
        # reveal the desktop behind defeats the point most of the
        # time, so this defaults off and is a deliberate opt-in per
        # window rather than inherited automatically. Kept simple
        # (a plain on/off toggle button, fixed opacity/instant
        # transition) rather than mirroring every one of the primary
        # window's sliders - this window has no settings popover/
        # Preferences dialog infrastructure to put them in.
        self.transparency_mode_enabled = False
        self.opacity_fade_timer = None

        self.set_default_size(800, 600)
        self.update_title(primary.current_preset_name)

        self.toolbar_view = Adw.ToolbarView()
        self.toolbar_view.set_extend_content_to_top_edge(True)

        self.header = Adw.HeaderBar()
        self.header.add_css_class("melange-header")
        self.header.set_show_title(True)

        # Same style/behavior as the primary window's own header
        # fullscreen button - reuses this window's existing
        # win.toggle-fullscreen action (see __init__ below), and its
        # icon is kept in sync the same way, via notify::fullscreened.
        # Kept as its own direct button (unlike Match Size/Find Main
        # Window below) - a toggle-style, quick-access control worth
        # seeing/reaching in one click, same reasoning as the primary
        # window's own header keeping Fullscreen even after moving
        # everything else into its menu.
        self.fullscreen_button = Gtk.Button(
            icon_name="view-fullscreen-symbolic",
            tooltip_text="Toggle Fullscreen",
            action_name="win.toggle-fullscreen"
        )

        # Far left, same as the main window: fullscreen is about the
        # content, kept apart from the window buttons.
        self.header.pack_start(self.fullscreen_button)

        # Match Main Window Size and Find Main Window are one-off,
        # infrequent actions - moved into this menu (from their own
        # direct header buttons) on request, once a 4th button
        # (Transparency) made the header noticeably crowded. Both need
        # real Gio.SimpleActions now (menu items can only invoke
        # actions, not arbitrary callbacks) - see their registration
        # below. Transparency Mode itself went the other way, into
        # this same menu rather than staying a direct button, matching
        # the primary window's own Transparency Mode being reachable
        # from its hamburger menu too - a plain checkable item here
        # since win.transparency-mode is already a stateful boolean
        # action.
        mirror_menu = Gio.Menu()
        mirror_menu.append("Match Main Window Size", "win.match-primary-size")
        mirror_menu.append("Find Main Window", "win.find-main-window")
        mirror_menu.append("Transparency Mode", "win.transparency-mode")

        self.menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            tooltip_text="Menu",
            menu_model=mirror_menu
        )

        self.header.pack_end(self.menu_button)

        self.toolbar_view.add_top_bar(self.header)

        self.picture = Gtk.Picture()

        # FILL rather than the default CONTAIN: always fill the whole
        # window, even if that means stretching/distorting the aspect
        # ratio, rather than letterboxing - a full-bleed mirror on a
        # second monitor reads better than black bars, and the user
        # asked for this specifically.
        self.picture.set_content_fit(Gtk.ContentFit.FILL)

        self.refresh_paintable()

        self.toolbar_view.set_content(self.picture)

        self.set_content(self.toolbar_view)

        # Drag-from-anywhere (not just the header bar), plus
        # double-click to raise/focus the primary - split across two
        # separate gesture types rather than one GestureClick calling
        # begin_move() straight from "pressed", which was tried first
        # and didn't work: begin_move() grabs the pointer for an
        # interactive move the moment the *first* press of a would-be
        # double-click happens, before GTK ever gets a chance to
        # recognize a second press following it - the click sequence
        # gets consumed by the move grab instead of being delivered as
        # a second discrete press. Gtk.GestureDrag only fires
        # drag-begin once real motion happens past its own built-in
        # threshold, so a plain double-click (no movement in between)
        # never triggers it at all, leaving the separate GestureClick
        # below free to see both presses and count them correctly.
        drag_gesture = Gtk.GestureDrag()
        drag_gesture.set_button(Gdk.BUTTON_PRIMARY)

        drag_gesture.connect(
            "drag-begin",
            self.on_picture_drag_begin
        )

        self.picture.add_controller(drag_gesture)

        click_gesture = Gtk.GestureClick()
        click_gesture.set_button(Gdk.BUTTON_PRIMARY)
        click_gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        click_gesture.connect(
            "pressed",
            self.on_picture_pressed
        )

        self.picture.add_controller(click_gesture)

        # Same double-click-raises-the-primary behavior, but for the
        # header bar specifically - nothing above covers it. CAPTURE
        # phase so this reliably sees every press (and can count a
        # real double-click) ahead of the header bar's own internal
        # click/drag handling, without claiming the sequence itself -
        # its native double-click-to-maximize keeps working alongside
        # this rather than being overridden.
        header_click = Gtk.GestureClick()
        header_click.set_button(Gdk.BUTTON_PRIMARY)
        header_click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        header_click.connect(
            "pressed",
            self.on_header_pressed
        )

        self.header.add_controller(header_click)

        # Same auto-hide behavior as the primary window's toolbar -
        # reveal on motion, hide again after a few seconds unless the
        # pointer is actually over the header bar - including the same
        # small-motion filter (see mouse_move).
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.mouse_move)
        self.add_controller(motion)

        header_motion = Gtk.EventControllerMotion()
        header_motion.connect("enter", self.toolbar_enter)
        header_motion.connect("leave", self.toolbar_leave)
        self.header.add_controller(header_motion)

        self.mouse_over_toolbar = False
        self.last_mouse_pos = None

        fullscreen_action = Gio.SimpleAction.new("toggle-fullscreen", None)

        fullscreen_action.connect(
            "activate",
            self.toggle_fullscreen
        )

        self.add_action(fullscreen_action)

        self.connect(
            "notify::fullscreened",
            self.update_fullscreen_button_icon
        )

        transparency_mode_action = Gio.SimpleAction.new_stateful(
            "transparency-mode",
            None,
            GLib.Variant("b", False)
        )

        transparency_mode_action.connect(
            "change-state",
            self.transparency_mode_changed
        )

        self.add_action(transparency_mode_action)

        match_primary_size_action = Gio.SimpleAction.new("match-primary-size", None)

        match_primary_size_action.connect(
            "activate",
            self.match_primary_size_clicked
        )

        self.add_action(match_primary_size_action)

        find_main_window_action = Gio.SimpleAction.new("find-main-window", None)

        find_main_window_action.connect(
            "activate",
            lambda action, param: self.primary.bring_to_attention()
        )

        self.add_action(find_main_window_action)

        escape_controller = Gtk.EventControllerKey()

        escape_controller.connect(
            "key-pressed",
            self.on_key_pressed
        )

        self.add_controller(escape_controller)

        # Workaround: maximizing was observed to leave the picture
        # showing broken/frozen content instead of continuing to track
        # the live source - worse on a rotated secondary monitor,
        # where the window itself resizes correctly but the picture's
        # content doesn't. A plain queue_draw() (an earlier, weaker
        # version of this fix) wasn't enough there - the paintable's
        # backing render state seems to need a genuine reset, not just
        # a repaint request, likely because maximizing onto a monitor
        # with a different transform/scale than the primary window's
        # own forces GTK to rebuild GL-backed render state that a
        # WidgetPaintable instance doesn't automatically follow.
        # Recreating the paintable outright (rather than reusing the
        # same instance) is the more thorough reset. Also covers
        # scale-factor changes generally (dragging the mirror onto a
        # differently-scaled monitor, not just maximizing there), since
        # that's the same underlying class of problem.
        self.connect(
            "notify::maximized",
            lambda *args: self.refresh_paintable()
        )

        # While the main window is hidden (minimized or fully covered)
        # the compositor stops its frame clock, the main
        # visualizer stops rendering, and the WidgetPaintable above
        # would show a frozen frame. Then show frames the main view
        # renders on this window's clock instead (render_detached).
        self.showing_detached = False
        self.detached_serial = -1
        self.picture.add_tick_callback(self.follow_primary_frames)

        self.connect(
            "notify::scale-factor",
            lambda *args: self.refresh_paintable()
        )

        # Reported directly: maximizing frozen on the rotated monitor,
        # then clicking a different window (so this one loses active
        # state) unfroze it on its own - meaning an active-state change
        # alone is enough to make GTK reconcile the broken render
        # state, with no maximize/scale-factor change involved at all.
        # Hooking that directly means a mirror stuck this way recovers
        # as soon as its focus changes for any reason, rather than
        # only on the two triggers above.
        self.connect(
            "notify::is-active",
            lambda *args: self.refresh_paintable()
        )

        # Pointer disappears after a moment's stillness in fullscreen.
        self.cursor_hider = FullscreenCursorHider(
            self, may_hide=lambda: not self.menu_button.get_active()
        )

        self.connect(
            "close-request",
            self.on_close_request
        )

    def on_header_pressed(self, gesture, n_press, x, y):

        if n_press >= 2:
            self.primary.bring_to_attention()

    def on_picture_pressed(self, gesture, n_press, x, y):

        if n_press >= 2:
            self.primary.bring_to_attention()

    def on_picture_drag_begin(self, gesture, start_x, start_y):

        # Reported: clicking the mirror while it's maximized made the
        # picture go blank/grey. begin_move() on an already-maximized
        # surface is a plausible trigger - dragging a maximized window
        # is meaningless anyway (there's nowhere to move it while
        # filling the monitor), so skip the move attempt entirely
        # rather than hand a maximized surface a move request.
        if self.is_maximized():
            return

        widget = gesture.get_widget()

        ok, bounds = widget.compute_bounds(self)

        if not ok:
            return

        self.get_surface().begin_move(
            gesture.get_current_event_device(),
            gesture.get_current_button(),
            bounds.get_x() + start_x,
            bounds.get_y() + start_y,
            gesture.get_current_event_time()
        )

    def toolbar_enter(self, controller, x, y):

        self.mouse_over_toolbar = True

        if self.hide_timer:
            GLib.source_remove(self.hide_timer)
            self.hide_timer = None

        self.toolbar_view.set_reveal_top_bars(True)

    def toolbar_leave(self, controller):

        self.mouse_over_toolbar = False

        # Replace, not add: an earlier timer (from mouse_move) left
        # running is one on_close_request can no longer cancel.
        if self.hide_timer:
            GLib.source_remove(self.hide_timer)

        self.hide_timer = GLib.timeout_add_seconds(
            3,
            self.hide_toolbar
        )

    # GTK sends a small synthetic motion event when the layout under
    # the pointer changes - including this header bar hiding. With no
    # filter here, that event revealed the bar again, so with the
    # pointer resting on a mirror the bar hid and came back every few
    # seconds, forever (reported on a maximized mirror). Same threshold
    # as the primary window and FullscreenCursorHider.
    MOVEMENT_THRESHOLD_PX = FullscreenCursorHider.MOVEMENT_THRESHOLD_PX

    def mouse_move(self, controller, x, y):

        if self.last_mouse_pos is not None:
            last_x, last_y = self.last_mouse_pos
            if (
                abs(x - last_x) < self.MOVEMENT_THRESHOLD_PX
                and abs(y - last_y) < self.MOVEMENT_THRESHOLD_PX
            ):
                return

        self.last_mouse_pos = (x, y)
        self.toolbar_view.set_reveal_top_bars(True)

        if self.hide_timer:
            GLib.source_remove(self.hide_timer)

        self.hide_timer = GLib.timeout_add_seconds(
            3,
            self.hide_toolbar
        )

    def hide_toolbar(self):

        self.hide_timer = None

        if self.mouse_over_toolbar:
            return False

        self.toolbar_view.set_reveal_top_bars(False)


        return False

    def follow_primary_frames(self, widget, frame_clock):

        primary = self.primary

        # The main window is closing (and closes its mirrors).
        if primary is None or getattr(primary, "_closing", False):
            return GLib.SOURCE_CONTINUE

        view = getattr(primary, "projectm_view", None)

        hidden = view is not None and view.frames_stalled()

        if hidden:
            due = view.frame_due(frame_clock.get_frame_time())
            texture = view.render_detached(force=not self.showing_detached) if (
                due or not self.showing_detached
            ) else view.detached_texture

            # Another mirror may have rendered this frame already.
            if texture is not None and (
                not self.showing_detached or view.detached_serial != self.detached_serial
            ):
                self.picture.set_paintable(texture)
                self.showing_detached = True
                self.detached_serial = view.detached_serial

        elif self.showing_detached:
            self.showing_detached = False
            self.detached_serial = -1
            self.refresh_paintable()

            if view is not None:
                view.end_detached()

        return GLib.SOURCE_CONTINUE

    def refresh_paintable(self):

        self.picture.set_paintable(
            Gtk.WidgetPaintable.new(self.primary.visualizer_widget())
        )

    def update_title(self, preset_name):

        title = f"Melange (Mirror {self.mirror_number})"

        if preset_name:
            title += f' - "{preset_name}"'

        self.set_title(title)

    def match_primary_size_clicked(self, action, param):

        self.set_default_size(
            self.primary.get_width(),
            self.primary.get_height()
        )

    def toggle_fullscreen(self, action, param):

        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def update_fullscreen_button_icon(self, window, param):

        self.fullscreen_button.set_icon_name(
            "view-restore-symbolic"
            if self.is_fullscreen()
            else "view-fullscreen-symbolic"
        )

    # Fixed 50% opacity and a short fixed fade rather than the primary
    # window's own configurable Opacity Level/Fade Speed sliders - this
    # window has no settings popover/Preferences dialog to put them
    # in, and a plain on/off toggle is all that was asked for.
    TRANSPARENCY_OPACITY = 0.5
    OPACITY_FADE_MS = 300
    OPACITY_FADE_TICK_MS = 16

    def transparency_mode_changed(self, action, value):

        action.set_state(value)

        self.transparency_mode_enabled = value.get_boolean()

        if self.transparency_mode_enabled:
            self.add_css_class("transparency-active")
        else:
            self.remove_css_class("transparency-active")

        self.animate_picture_opacity(
            self.TRANSPARENCY_OPACITY if self.transparency_mode_enabled else 1.0
        )

    # Same mechanism as window.py's animate_opacity, applied to
    # self.picture (this window's equivalent of the primary's
    # toast_overlay - the content below the header) instead of the
    # whole window, so the header bar - and this button, the only way
    # to turn it back off - always stays fully visible.
    def animate_picture_opacity(self, target):

        if self.opacity_fade_timer:
            GLib.source_remove(self.opacity_fade_timer)
            self.opacity_fade_timer = None

        start = self.picture.get_opacity()
        start_time = GLib.get_monotonic_time()

        def step():

            elapsed_ms = (GLib.get_monotonic_time() - start_time) / 1000

            t = min(1.0, elapsed_ms / self.OPACITY_FADE_MS)

            self.picture.set_opacity(start + (target - start) * t)

            if t >= 1.0:
                self.opacity_fade_timer = None
                return False

            return True

        self.opacity_fade_timer = GLib.timeout_add(
            self.OPACITY_FADE_TICK_MS, step
        )

    def on_key_pressed(self, controller, keyval, keycode, state):

        if keyval == Gdk.KEY_Escape and self.is_fullscreen():
            self.unfullscreen()
            return True

        return False

    def on_close_request(self, window):

        self.cursor_hider.stop()

        # Pending timers would otherwise fire on (and keep alive) the
        # closed window - same cleanup aux_window.py already does.
        for timer_name in ("hide_timer", "opacity_fade_timer"):
            timer = getattr(self, timer_name, None)
            if timer:
                GLib.source_remove(timer)
                setattr(self, timer_name, None)

        if self in self.primary.mirror_windows:
            self.primary.mirror_windows.remove(self)
            self.primary.rebuild_mirror_windows_menu()

        # Returning False here (the usual "let the default handler run"
        # convention for this signal) left the window fully alive -
        # confirmed via get_visible() staying True - regardless of
        # whether a plain return or an explicit self.destroy() came
        # first. Destroying from an idle callback (deferring past this
        # signal's own emission) and returning True ("this is handled,
        # don't do anything further") is what actually tears it down;
        # get_visible() correctly flips to False right after.
        GLib.idle_add(
            self.destroy_and_dispose,
            priority=GLib.PRIORITY_DEFAULT
        )

        return True

    # destroy() alone left closed windows in memory for the rest of the
    # session. Child widgets/controllers stored as attributes (e.g.
    # self.drawing_area) hold callbacks bound to this window's methods
    # (set_draw_func, gesture/notify handlers...), so: window's Python
    # attributes -> child GObject -> C-side callback -> window. That
    # loop passes through GTK's C code, which Python's GC can't see
    # into, and run_dispose() doesn't break it either (the children
    # stay alive through our own attribute references). Dropping the
    # attributes once the window is torn down does: the children are
    # then finalized, their callbacks released, and the window, its
    # buffers and Cairo surfaces are actually freed. Event controllers
    # and win.* actions attached to the window itself form the same
    # loop through the window's own GObject (which GTK only releases on
    # finalize), so those are removed explicitly first.
    def destroy_and_dispose(self):

        self.destroy()

        for controller in list(self.observe_controllers()):
            self.remove_controller(controller)

        for action_name in self.list_actions():
            self.remove_action(action_name)

        self.run_dispose()

        # destroy() unmaps the window, which can still send the header
        # bar a "leave" (arming hide_timer after on_close_request
        # cancelled it). A timer firing after the clear below raised
        # AttributeError on the emptied window, so cancel every one.
        for name, value in list(self.__dict__.items()):
            if name.endswith("_timer") and isinstance(value, int) and value > 0:
                # Some callbacks don't reset their id when they finish;
                # removing a finished source would log a GLib warning.
                source = GLib.MainContext.default().find_source_by_id(value)
                if source is not None and not source.is_destroyed():
                    source.destroy()

        self.__dict__.clear()

        return False
