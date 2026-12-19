# now_playing.py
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

import time

from gi.repository import Gio, GLib

# The standard Linux desktop "what's playing" interface - Spotify,
# browsers, VLC, Rhythmbox etc. all implement this on the session bus.
# Melange itself only ever captures raw system audio (GStreamer) and
# has no other way to know a track's title/artist/artwork.
# How long the Position poll waits for a player, in ms.
POSITION_TIMEOUT_MS = 250

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_ROOT_IFACE = "org.mpris.MediaPlayer2"
MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"

ACTIVE_STATUSES = ("Playing", "Paused")


class NowPlayingWatcher:

    # on_change(info) is called with either None (nothing Playing or
    # Paused anywhere) or a dict {"bus_name", "title", "artist",
    # "art_url", "status", "length_us"}.
    #
    # on_players_changed(identities), if given, is called whenever the
    # set of known players changes - identities is {bus_name: display
    # name}, letting a UI build a "pick a source" list without having
    # to poll for it.
    def __init__(self, on_change, on_players_changed=None):

        self.on_change = on_change
        self.on_players_changed = on_players_changed

        self.players = {}
        self.identities = {}
        # Each player's DesktopEntry (its app ID: "firefox",
        # "org.videolan.VLC"...) - usually also its icon name; used for
        # Now Playing's "Player's Icon" placeholder.
        self.desktop_entries = {}
        self.last_active = {}
        self.preferred_source = None
        # Players whose proxy is still being set up (see _add_player).
        self._pending = set()

        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        self._subscription_id = self.bus.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_name_owner_changed
        )

        # Deferred rather than called directly here - a player already
        # active on the bus at construction time made this fire
        # on_change synchronously, mid-__init__, before the caller's
        # own `self.now_playing_watcher = NowPlayingWatcher(...)`
        # assignment had actually completed. window.py's on_change
        # callback (on_now_playing_changed) reaches back into
        # self.now_playing_watcher, which didn't exist yet -
        # AttributeError, but only when something happened to already
        # be playing at the exact moment a MelangeWindow was
        # constructed (confirmed: reproduced by real MPRIS state on a
        # live system, not something a quiet-at-startup test would
        # ever hit). GLib.idle_add runs this on the next main loop
        # iteration instead, by which point construction (and the
        # assignment) has genuinely finished.
        GLib.idle_add(self._discover_existing_players)

    # None means "Auto" (the default best-guess heuristic below).
    # Falls straight back to auto, rather than showing nothing, if the
    # chosen source isn't currently known - covers both picking a
    # source that's since closed and a stale choice restored before
    # its player has (re)appeared on the bus.
    def set_preferred_source(self, bus_name):

        self.preferred_source = bus_name if bus_name in self.players else None
        self._report_active()

    def _discover_existing_players(self):

        try:
            bus_proxy = Gio.DBusProxy.new_sync(
                self.bus, Gio.DBusProxyFlags.NONE, None,
                "org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", None
            )

            result = bus_proxy.call_sync(
                "ListNames", None, Gio.DBusCallFlags.NONE, -1, None
            )

        except GLib.Error:
            return

        for name in result.unpack()[0]:
            if name.startswith(MPRIS_PREFIX):
                self._add_player(name)

    def _on_name_owner_changed(
        self, connection, sender, path, interface, signal, params
    ):

        name, old_owner, new_owner = params.unpack()

        if not name.startswith(MPRIS_PREFIX):
            return

        if new_owner and not old_owner:
            self._add_player(name)
        elif old_owner and not new_owner:
            self._remove_player(name)

    # Everything here is asynchronous: a player that has stopped
    # answering on D-Bus (seen with Tsukimi) made the old blocking
    # DBusProxy.new_sync calls freeze the whole window for up to
    # D-Bus's 25 s timeout per player, at startup. Now a stuck player
    # just never shows up, and one that answers late appears late.
    def _add_player(self, name):

        if name in self.players or name in self._pending:
            return

        self._pending.add(name)
        Gio.DBusProxy.new(
            self.bus, Gio.DBusProxyFlags.NONE, None,
            name, MPRIS_PATH, MPRIS_PLAYER_IFACE, None,
            self._on_player_proxy_ready, name
        )

    def _on_player_proxy_ready(self, source, result, name):

        try:
            proxy = Gio.DBusProxy.new_finish(result)
        except GLib.Error:
            self._pending.discard(name)
            return

        # Gone (NameOwnerChanged) while the proxy was being made.
        if name not in self._pending:
            return
        self._pending.discard(name)

        proxy.connect("g-properties-changed", self._on_properties_changed, name)

        self.players[name] = proxy
        self.identities[name] = self._fallback_identity(name)
        self.last_active[name] = time.monotonic()

        self._notify_players_changed()
        self._report_active()

        # The display name and icon come from the root interface.
        Gio.DBusProxy.new(
            self.bus, Gio.DBusProxyFlags.NONE, None,
            name, MPRIS_PATH, MPRIS_ROOT_IFACE, None,
            self._on_root_proxy_ready, (name, proxy)
        )

    # org.mpris.MediaPlayer2.Identity (the *root* MPRIS interface, not
    # .Player) is the player's own human-readable name ("Firefox",
    # "Feishin", ...). Until it arrives (or if it never does) the name
    # comes from the bus name itself (see _fallback_identity), so a
    # source selector never has to show a raw/blank entry.
    def _on_root_proxy_ready(self, source, result, data):

        name, player_proxy = data

        try:
            root_proxy = Gio.DBusProxy.new_finish(result)
        except GLib.Error:
            return

        # Removed, or replaced by a newer instance, in the meantime.
        if self.players.get(name) is not player_proxy:
            return

        entry = root_proxy.get_cached_property("DesktopEntry")
        if entry:
            self.desktop_entries[name] = entry.get_string()

        identity = root_proxy.get_cached_property("Identity")
        if identity and identity.get_string():
            self.identities[name] = identity.get_string()

        self._notify_players_changed()
        self._report_active()

    # Strips the well-known prefix and any trailing ".instanceN"-style
    # suffix some players append.
    def _fallback_identity(self, name):

        short = name[len(MPRIS_PREFIX):].split(".instance")[0]

        return short or name

    def _remove_player(self, name):

        self._pending.discard(name)

        self.desktop_entries.pop(name, None)
        self.players.pop(name, None)
        self.identities.pop(name, None)
        self.last_active.pop(name, None)

        if self.preferred_source == name:
            self.preferred_source = None

        self._notify_players_changed()
        self._report_active()

    def _notify_players_changed(self):

        if self.on_players_changed:
            self.on_players_changed(dict(self.identities))

    # Only bumps last_active on an actual transition *into* an active
    # status, not on every properties-changed signal - a real player
    # emits those constantly for routine playback-position ticks
    # unrelated to the user's intent, which (confirmed against real
    # running players, not just a mock) otherwise keeps a chatty
    # already-active player perpetually "more recent" than one that
    # just started, making the choice of which player to show
    # effectively arbitrary/flickery whenever more than one is active
    # at once.
    def _on_properties_changed(self, proxy, changed, invalidated, name):

        if changed.unpack().get("PlaybackStatus") in ACTIVE_STATUSES:
            self.last_active[name] = time.monotonic()

        self._report_active()

    def _report_active(self):

        if self.preferred_source:

            proxy = self.players.get(self.preferred_source)

            if proxy and self._playback_status(proxy) in ACTIVE_STATUSES:
                self.on_change(self._info_from_proxy(self.preferred_source, proxy))
                return

            self.on_change(None)
            return

        active = [
            name for name, proxy in self.players.items()
            if self._playback_status(proxy) in ACTIVE_STATUSES
        ]

        if not active:
            self.on_change(None)
            return

        # Playing outranks Paused outright; within the same tier,
        # whichever most recently transitioned into that tier wins.
        active.sort(
            key=lambda n: (
                self._playback_status(self.players[n]) == "Playing",
                self.last_active.get(n, 0)
            ),
            reverse=True
        )

        self.on_change(self._info_from_proxy(active[0], self.players[active[0]]))

    def stop(self):
        """Unsubscribe from D-Bus signals and drop all player proxies so
        the watcher can be garbage-collected."""

        if getattr(self, "_subscription_id", None) is not None:
            self.bus.signal_unsubscribe(self._subscription_id)
            self._subscription_id = None

        for proxy in list(self.players.values()):
            try:
                proxy.disconnect_by_func(self._on_properties_changed)
            except Exception:
                pass

        self.players.clear()
        self.identities.clear()
        self.last_active.clear()
        self.desktop_entries.clear()
        self.on_change = None
        self.on_players_changed = None
        self.bus = None

    def _info_from_proxy(self, bus_name, proxy):

        metadata_variant = proxy.get_cached_property("Metadata")
        metadata = metadata_variant.unpack() if metadata_variant else {}

        artists = metadata.get("xesam:artist", [])

        return {
            "bus_name": bus_name,
            "title": metadata.get("xesam:title", ""),
            "artist": ", ".join(artists) if artists else "",
            "album": metadata.get("xesam:album", ""),
            "art_url": metadata.get("mpris:artUrl", ""),
            "status": self._playback_status(proxy),
            "length_us": metadata.get("mpris:length", 0),
            "identity": self.identities.get(bus_name, ""),
            "desktop_entry": self.desktop_entries.get(bus_name, ""),
        }

    def _playback_status(self, proxy):

        status = proxy.get_cached_property("PlaybackStatus")

        return status.get_string() if status else None

    # Position (playback progress, microseconds) is explicitly *not*
    # meant to be relied on via PropertiesChanged per the MPRIS spec -
    # players only signal on a real seek, not continuously as it
    # advances - so this is a one-off synchronous Properties.Get,
    # meant to be called by a UI on its own timer rather than cached
    # here. Returns None if the player doesn't support/expose it.
    def get_position_us(self, bus_name):

        proxy = self.players.get(bus_name)

        if not proxy:
            return None

        try:
            result = self.bus.call_sync(
                bus_name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", (MPRIS_PLAYER_IFACE, "Position")),
                GLib.VariantType.new("(v)"),
                # Called on a UI timer: a stuck player must not freeze
                # the window (the default timeout is 25 s).
                Gio.DBusCallFlags.NONE, POSITION_TIMEOUT_MS, None
            )

            return result.unpack()[0]

        except GLib.Error:
            return None
