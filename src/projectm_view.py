# projectm_view.py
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

"""Melange's visualizer: native MilkDrop rendering with libprojectM in a
Gtk.GLArea.

Replaced the earlier Butterchurn/WebKitGTK renderer. See
docs/projectm-exploration.md for the background and the integration
problems worked around below.
"""

import array
import math
import ctypes
import locale
import os
import time
import zipfile
from pathlib import Path
from typing import NamedTuple

from gi.repository import Gdk, Gtk, GLib

# projectM's "Cream of the Crop" collection (Category/Subfolder/*.milk)
# and the MilkDrop texture pack, both installed by flatpak modules into
# pkgdatadir next to this module's own directory (see
# com.cameronlp.Melange.json). The presets ship as one zip
# (flatpak/pack_presets.py: ~30 MB instead of ~131 MB of loose files)
# and are loaded straight from it. MELANGE_PROJECTM_PRESETS can point
# at a .zip or a plain folder instead, e.g. when running from a source
# tree.
PRESET_SOURCE = Path(os.environ.get(
    "MELANGE_PROJECTM_PRESETS",
    Path(__file__).resolve().parent.parent / "projectm-presets.zip"
))
TEXTURE_DIR = Path(os.environ.get(
    "MELANGE_PROJECTM_TEXTURES",
    Path(__file__).resolve().parent.parent / "projectm-textures"
))

LIBRARY_NAME = os.environ.get("MELANGE_PROJECTM_LIB", "libprojectM-4.so.4")

PROJECTM_STEREO = 2
GL_DRAW_FRAMEBUFFER_BINDING = 0x8CA6
GL_FRAMEBUFFER = 0x8D40
GL_COLOR_BUFFER_BIT = 0x4000
GL_READ_FRAMEBUFFER = 0x8CA8
GL_DRAW_FRAMEBUFFER = 0x8CA9
GL_TEXTURE_2D = 0x0DE1
GL_RGBA8 = 0x8058
GL_RGBA = 0x1908
GL_UNSIGNED_BYTE = 0x1401
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_LINEAR = 0x2601
GL_NEAREST = 0x2600
GL_SYNC_GPU_COMMANDS_COMPLETE = 0x9117
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_BLEND = 0x0BE2
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_ZERO = 0x0000
GL_ONE = 0x0001
GL_TRIANGLE_STRIP = 0x0005
GL_VERTEX_SHADER = 0x8B31
GL_FRAGMENT_SHADER = 0x8B30
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82

# Used as projectM's own preset duration while beat cuts are on: it then
# never asks for a timed switch, only beat-triggered ones (Melange's
# PresetManager does the timed cycling).
NEVER_SECONDS = 1.0e9

# At most this much captured audio waits for the next frame (0.25s of
# 44.1kHz stereo S16) - same bound as window.py's MAX_PENDING_AUDIO_BYTES.
MAX_PENDING_AUDIO_BYTES = 44100

SMOOTH_TRANSITION_SECONDS = 2.0

# Brightness: a fullscreen translucent black quad blended over each
# finished frame, so presets that strobe too brightly can be toned
# down. gl_VertexID supplies the corner positions, so no attribute
# buffers are needed - just an empty vertex array object.
BRIGHTNESS_VERTEX_SOURCE = """#version 330 core
const vec2 corners[4] = vec2[4](
    vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(-1.0, 1.0), vec2(1.0, 1.0)
);
void main() {
    gl_Position = vec4(corners[gl_VertexID], 0.0, 1.0);
}
"""

BRIGHTNESS_FRAGMENT_SOURCE = """#version 330 core
uniform vec4 dim_color;
out vec4 frag_color;
void main() {
    frag_color = dim_color;
}
"""

_PresetSwitchRequestedCallback = ctypes.CFUNCTYPE(None, ctypes.c_bool, ctypes.c_void_p)

_PresetFailedCallback = ctypes.CFUNCTYPE(
    None, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p
)

_lib = None
_gl = None
_load_error = None


def _load_libraries():

    global _lib, _gl, _load_error

    if _lib is not None or _load_error is not None:
        return _lib is not None

    try:
        lib = ctypes.CDLL(LIBRARY_NAME)
        gl = ctypes.CDLL("libGL.so.1")
    except OSError as error:
        _load_error = str(error)
        return False

    lib.projectm_create.restype = ctypes.c_void_p
    lib.projectm_destroy.argtypes = [ctypes.c_void_p]
    lib.projectm_set_window_size.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t
    ]
    lib.projectm_load_preset_file.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_bool
    ]
    lib.projectm_load_preset_data.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_bool
    ]
    lib.projectm_pcm_add_int16.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_int
    ]
    lib.projectm_set_preset_locked.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    lib.projectm_set_soft_cut_duration.argtypes = [ctypes.c_void_p, ctypes.c_double]
    lib.projectm_set_hard_cut_duration.argtypes = [ctypes.c_void_p, ctypes.c_double]
    lib.projectm_set_hard_cut_enabled.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    lib.projectm_set_hard_cut_sensitivity.argtypes = [ctypes.c_void_p, ctypes.c_float]
    lib.projectm_set_preset_duration.argtypes = [ctypes.c_void_p, ctypes.c_double]
    lib.projectm_set_mesh_size.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
    lib.projectm_set_fps.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    lib.projectm_set_preset_switch_requested_event_callback.argtypes = [
        ctypes.c_void_p, _PresetSwitchRequestedCallback, ctypes.c_void_p
    ]
    lib.projectm_set_texture_search_paths.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t
    ]
    lib.projectm_set_preset_switch_failed_event_callback.argtypes = [
        ctypes.c_void_p, _PresetFailedCallback, ctypes.c_void_p
    ]
    lib.projectm_opengl_render_frame.argtypes = [ctypes.c_void_p]

    if hasattr(lib, "projectm_opengl_render_frame_fbo"):
        lib.projectm_opengl_render_frame_fbo.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32
        ]

    gl.glGetIntegerv.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
    gl.glBindFramebuffer.argtypes = [ctypes.c_uint, ctypes.c_uint]
    gl.glColorMask.argtypes = [ctypes.c_ubyte] * 4
    gl.glClearColor.argtypes = [ctypes.c_float] * 4
    gl.glClear.argtypes = [ctypes.c_uint]
    gl.glGenFramebuffers.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glDeleteFramebuffers.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glGenTextures.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glDeleteTextures.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glBindTexture.argtypes = [ctypes.c_uint, ctypes.c_uint]
    gl.glTexImage2D.argtypes = [
        ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p
    ]
    gl.glTexParameteri.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
    gl.glFramebufferTexture2D.argtypes = [
        ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_int
    ]
    gl.glBlitFramebuffer.argtypes = [ctypes.c_int] * 8 + [ctypes.c_uint, ctypes.c_uint]
    gl.glFlush.argtypes = []
    gl.glFenceSync.argtypes = [ctypes.c_uint, ctypes.c_uint]
    gl.glFenceSync.restype = ctypes.c_void_p
    gl.glDeleteSync.argtypes = [ctypes.c_void_p]

    # Brightness pass (see apply_brightness): blending plus a tiny
    # shader program that draws a fullscreen quad.
    gl.glEnable.argtypes = [ctypes.c_uint]
    gl.glDisable.argtypes = [ctypes.c_uint]
    gl.glIsEnabled.argtypes = [ctypes.c_uint]
    gl.glIsEnabled.restype = ctypes.c_ubyte
    gl.glBlendFuncSeparate.argtypes = [ctypes.c_uint] * 4
    gl.glViewport.argtypes = [ctypes.c_int] * 4
    gl.glGenVertexArrays.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glDeleteVertexArrays.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
    gl.glBindVertexArray.argtypes = [ctypes.c_uint]
    gl.glCreateShader.argtypes = [ctypes.c_uint]
    gl.glCreateShader.restype = ctypes.c_uint
    gl.glShaderSource.argtypes = [
        ctypes.c_uint, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int)
    ]
    gl.glCompileShader.argtypes = [ctypes.c_uint]
    gl.glGetShaderiv.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
    gl.glGetShaderInfoLog.argtypes = [
        ctypes.c_uint, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t), ctypes.c_char_p
    ]
    gl.glDeleteShader.argtypes = [ctypes.c_uint]
    gl.glCreateProgram.argtypes = []
    gl.glCreateProgram.restype = ctypes.c_uint
    gl.glAttachShader.argtypes = [ctypes.c_uint, ctypes.c_uint]
    gl.glLinkProgram.argtypes = [ctypes.c_uint]
    gl.glGetProgramiv.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
    gl.glGetProgramInfoLog.argtypes = [
        ctypes.c_uint, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t), ctypes.c_char_p
    ]
    gl.glDeleteProgram.argtypes = [ctypes.c_uint]
    gl.glUseProgram.argtypes = [ctypes.c_uint]
    gl.glGetUniformLocation.argtypes = [ctypes.c_uint, ctypes.c_char_p]
    gl.glGetUniformLocation.restype = ctypes.c_int
    gl.glUniform4f.argtypes = [
        ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float
    ]
    gl.glDrawArrays.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_int]

    _lib, _gl = lib, gl

    return True


def availability():
    """(available, reason) - whether libprojectM and presets can be used."""

    if not _load_libraries():
        return False, f"libprojectM couldn't be loaded ({_load_error})"

    if not find_presets():
        return False, f"No .milk presets found in {PRESET_SOURCE}"

    return True, ""


class ZipPreset(NamedTuple):
    """A preset inside the bundled zip, by its member path
    (e.g. "Dancer/Whirl/name.milk")."""

    member: str

    @property
    def stem(self):

        return Path(self.member).stem


_archive = None


def _open_archive():

    global _archive

    if _archive is None:
        _archive = zipfile.ZipFile(PRESET_SOURCE)

    return _archive


def _is_shown(parts):

    # Folders starting with "!" (e.g. "! Transition") hold presets meant
    # for transitions, not for showing on their own.
    return not any(part.startswith("!") for part in parts)


def find_presets():
    """Every bundled preset: ZipPreset entries when PRESET_SOURCE is a
    zip, Paths when it's a folder."""

    if PRESET_SOURCE.is_file():
        try:
            names = _open_archive().namelist()
        except (OSError, zipfile.BadZipFile) as error:
            print("projectM: couldn't open preset archive:", error)
            return []

        return sorted(
            ZipPreset(name) for name in names
            if name.endswith(".milk") and _is_shown(Path(name).parts)
        )

    if PRESET_SOURCE.is_dir():
        return sorted(
            path for path in PRESET_SOURCE.rglob("*.milk")
            if _is_shown(path.relative_to(PRESET_SOURCE).parts)
        )

    return []


def preset_catalog():
    """{display name: preset} for the bundled presets (ZipPreset or
    Path). Names are file stems (unique across the whole Cream of the
    Crop collection); should a stem ever repeat, its folder path is
    appended to keep names unique."""

    presets = find_presets()
    stems = {}

    for preset in presets:
        stems[preset.stem] = stems.get(preset.stem, 0) + 1

    catalog = {}

    for preset in presets:
        name = preset.stem

        if stems[name] > 1:
            name = f"{name} ({'/'.join(preset_folders(preset))})"

        catalog[name] = preset

    return catalog


def read_preset_bytes(preset):
    """The .milk file contents of a bundled ZipPreset or a file Path, or
    None if it can't be read."""

    try:
        if isinstance(preset, ZipPreset):
            return _open_archive().read(preset.member)
        return Path(preset).read_bytes()
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


def preset_folders(preset):
    """The folder names above a bundled preset, e.g. ("Dancer", "Whirl");
    () for a file loaded from elsewhere."""

    if isinstance(preset, ZipPreset):
        return Path(preset.member).parts[:-1]

    try:
        return Path(preset).relative_to(PRESET_SOURCE).parts[:-1]
    except ValueError:
        return ()


BASS_FFT_SIZE = 512
BASS_MAX_HZ = 250
_bass_fft = None


def _bass_level(samples):
    """Summed FFT magnitudes below BASS_MAX_HZ of the newest
    BASS_FFT_SIZE frames (S16 stereo, mixed to mono), or None if
    libgstfft isn't there or there aren't enough samples."""

    global _bass_fft

    if _bass_fft is None:
        try:
            lib = ctypes.CDLL("libgstfft-1.0.so.0")
            lib.gst_fft_f32_new.restype = ctypes.c_void_p
            lib.gst_fft_f32_new.argtypes = [ctypes.c_int, ctypes.c_bool]
            lib.gst_fft_f32_fft.restype = None
            lib.gst_fft_f32_fft.argtypes = [ctypes.c_void_p] * 3
            handle = lib.gst_fft_f32_new(BASS_FFT_SIZE, False)
            if not handle:
                raise OSError("gst_fft_f32_new failed")
            _bass_fft = (
                lib.gst_fft_f32_fft, handle,
                (ctypes.c_float * BASS_FFT_SIZE)(),
                (ctypes.c_float * (BASS_FFT_SIZE + 2))(),
            )
        except (OSError, AttributeError) as error:
            print("Reactivity: libgstfft unavailable:", error)
            _bass_fft = False

    if not _bass_fft or len(samples) < BASS_FFT_SIZE * 2:
        return None

    run, handle, time_data, freq_data = _bass_fft
    tail = samples[-BASS_FFT_SIZE * 2:]
    time_data[:] = [(l + r) * 0.5 for l, r in zip(tail[0::2], tail[1::2])]
    run(handle, time_data, freq_data)

    top = int(BASS_MAX_HZ * BASS_FFT_SIZE / 44100) + 1
    pairs = freq_data[2:2 + top * 2]
    return sum(map(math.hypot, pairs[0::2], pairs[1::2]))


class ProjectMView(Gtk.GLArea):

    # Frames drawn so far (the FPS counter reads the difference once a
    # second). A class default so a cleared instance still reads as 0.
    frames_drawn = 0
    """Renders presets it's told to load - navigation, history, the
    queue and cycling live in preset_manager.PresetManager."""

    def __init__(self, on_preset_failed=None):

        super().__init__()

        # on_preset_failed(preset, reason) - called on the main loop with
        # the ZipPreset/Path that was being loaded.
        self.on_preset_failed_callback = on_preset_failed

        self.handle = None
        self.size_known = False
        self.pending_audio = bytearray()
        self.requested_preset = None  # (preset, smooth), loaded on next render
        self.loading_preset = None
        self.transition_seconds = SMOOTH_TRANSITION_SECONDS

        # on_beat() - called on the main loop when beat cuts are on and
        # projectM detects a beat strong enough to change preset.
        self.on_beat = None

        # Settings (Preferences > Audio / Playback / Rendering); applied
        # when the projectM instance exists, see apply_settings.
        self.sensitivity = 1.0
        # Reactivity: 1.0 = as captured. Above 1 each frame's audio is
        # pushed further from the recent average loudness (louder when
        # louder, quieter when quieter), so presets' bass/mid/treb -
        # which projectM measures against a long-term average - swing
        # more. projectm_set_beat_sensitivity would be the obvious
        # knob, but libprojectM 4.1 stores it and never reads it.
        self.reactivity = 1.0
        self.loudness_average = 0.0
        self.reactivity_tail = array.array("h")
        self.log_gain_average = 0.0
        self.mesh_size = (48, 36)
        self.frame_rate_cap = 60         # 0 = every frame the display shows
        self.render_scale = 1.0
        self.beat_cuts_enabled = False
        self.beat_threshold = 2.0
        self.beat_min_seconds = 10.0

        # Brightness: 1.0 = full. Below that, a translucent black
        # quad is blended over every finished frame (apply_brightness)
        # to tone down presets that flash too brightly.
        self.brightness = 1.0
        self.brightness_program = None  # (program, uniform, vao) | False once

        self.last_frame_time = None
        self.offscreen = None            # (framebuffer, texture, width, height)

        # Pause: the last frame is kept in `frozen` and redrawn as-is
        # (GTK can ask for a redraw at any time, e.g. when the header
        # hides); projectM does no work and audio is dropped.
        self.paused = False
        self.freeze_pending = False

        # Color sampling for the mini visualizers' "Main Visualizer"
        # palette: twice a second the frame is shrunk on the GPU to
        # 32x32 and read back (4 KB). on_colors(bytes RGBA) gets it;
        # None = off.
        self.on_colors = None
        # Optional () -> bool: whether anyone wants the colors right
        # now. Asked at most once per sampling interval; when it says
        # no, the readback (a GPU blit plus a blocking glReadPixels)
        # is skipped entirely.
        self.colors_wanted = None
        self.color_sample = None         # (framebuffer, texture, 32, 32)
        self.last_color_sample = 0.0
        # How often the frame is sampled for "Main Visualizer" colors,
        # in seconds. Set from the main window's Color Sampling Rate.
        self.color_sample_interval = 0.15
        self.frozen = None               # (framebuffer, texture, width, height)

        # Detached rendering (render_detached): while the main window is
        # hidden (minimized or covered) its frame clock stops, and so
        # does on_render - mirrors then show frames rendered here into
        # textures. `detached_stage` is projectM's target; each frame is
        # flipped into a texture from `detached_free` (reused once GTK
        # lets go of it, see release_detached).
        self.detached_stage = None       # (framebuffer, texture, width, height)
        self.detached_free = []          # released export buffers
        self.detached_in_use = 0
        self.detached_out = {}           # texture id -> (buffer, fence) GTK holds
        self.detached_done_fences = []   # deleted next time GL is current
        self.detached_texture = None     # latest Gdk.Texture
        self.detached_serial = 0         # bumped per detached frame
        self.last_detached_time = 0.0
        self.last_tick = time.monotonic()   # see frames_stalled

        self.set_required_version(3, 3)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.connect("realize", self.on_realize)
        self.connect("unrealize", self.on_unrealize)
        self.connect("render", self.on_render)
        self.connect("resize", self.on_resize)

        self.add_tick_callback(self.on_tick)

    # --- lifecycle ------------------------------------------------------

    def on_realize(self, area):

        # projectM parses .milk numbers with the C library's locale-
        # dependent functions, and GTK switches the process to the
        # user's locale. Under a comma-decimal locale (e.g. nb_NO)
        # every preset value mis-parses and everything renders black,
        # so numeric formatting has to stay "C" while projectM is used.
        locale.setlocale(locale.LC_NUMERIC, "C")

        self.make_current()

        if self.get_error() is not None:
            print("projectM: GL context error:", self.get_error().message)
            return

        self.handle = _lib.projectm_create()

        if not self.handle:
            print("projectM: projectm_create() failed")
            return

        self._failed_callback = _PresetFailedCallback(self.on_preset_failed)
        _lib.projectm_set_preset_switch_failed_event_callback(
            self.handle, self._failed_callback, None
        )
        self._switch_requested_callback = _PresetSwitchRequestedCallback(
            self.on_preset_switch_requested
        )
        _lib.projectm_set_preset_switch_requested_event_callback(
            self.handle, self._switch_requested_callback, None
        )
        _lib.projectm_set_soft_cut_duration(self.handle, self.transition_seconds)

        if TEXTURE_DIR.is_dir():
            paths = (ctypes.c_char_p * 1)(str(TEXTURE_DIR).encode())
            _lib.projectm_set_texture_search_paths(self.handle, paths, 1)

        self.size_known = False
        self.apply_settings()

    def on_unrealize(self, area):

        self.make_current()
        self.free_offscreen()
        self.frozen = self.free_buffer(self.frozen)
        self.free_detached()
        self.color_sample = self.free_buffer(self.color_sample)
        self.brightness_program = self.free_brightness_program(self.brightness_program)

        if self.handle:
            _lib.projectm_destroy(self.handle)
            self.handle = None

    def on_resize(self, area, width, height):

        if self.handle and self.size_known:
            _lib.projectm_set_window_size(self.handle, *self.render_size(width, height))

    def render_size(self, width, height):

        return (
            max(1, round(width * self.render_scale)),
            max(1, round(height * self.render_scale)),
        )

    def on_tick(self, widget, frame_clock):

        self.last_tick = time.monotonic()

        if self.frame_due(frame_clock.get_frame_time()):
            self.queue_render()

        return GLib.SOURCE_CONTINUE

    def frame_due(self, frame_time_us):
        """Whether the next frame should be drawn now: not while paused,
        and only as often as the Frame Rate cap allows (a little early
        is fine - frames only come at the display rate). Asked by this
        widget's own frame clock, and by a mirror's while the main
        window is hidden (see render_detached)."""

        if self.paused and not self.freeze_pending:
            return False

        if self.frame_rate_cap > 0:
            now = frame_time_us / 1_000_000

            if (
                self.last_frame_time is not None
                and now - self.last_frame_time < 0.9 / self.frame_rate_cap
            ):
                return False

            self.last_frame_time = now

        return True

    # --- rendering ------------------------------------------------------

    def on_render(self, area, context):

        if not self.handle:
            return True

        scale = self.get_scale_factor()
        width, height = self.get_width() * scale, self.get_height() * scale

        if width <= 0 or height <= 0:
            return True

        framebuffer = ctypes.c_int(0)
        _gl.glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, ctypes.byref(framebuffer))

        self.draw_frame(framebuffer.value, width, height)

        return True

    def draw_frame(self, framebuffer, width, height):
        """One frame into `framebuffer` (width x height device pixels):
        the GLArea's own, or detached_stage (render_detached)."""

        self.frames_drawn += 1

        if self.paused and self.frozen is not None and not self.freeze_pending:
            _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)
            self.draw_frozen_frame(width, height)
            return

        # Unpaused: the kept frame (a full-size RGBA texture + FBO, ~33
        # MB of video memory at 4K) is no longer needed. Freed here
        # rather than in set_paused, where the GL context may not be
        # current.
        if not self.paused and self.frozen is not None:
            self.frozen = self.free_buffer(self.frozen)

        # The area is still 0x0 at realize, so presets are only loaded
        # once there's a real size.
        if not self.size_known:
            self.size_known = True
            _lib.projectm_set_window_size(self.handle, *self.render_size(width, height))

        if self.requested_preset is not None:
            preset, smooth = self.requested_preset
            self.requested_preset = None
            self.loading_preset = preset

            if isinstance(preset, ZipPreset):
                try:
                    data = _open_archive().read(preset.member)
                except (OSError, KeyError, zipfile.BadZipFile) as error:
                    self.report_failure(preset, str(error))
                else:
                    _lib.projectm_load_preset_data(self.handle, data, smooth)
            else:
                _lib.projectm_load_preset_file(self.handle, str(preset).encode(), smooth)

        if self.pending_audio:
            data = self.scaled_audio(bytes(self.pending_audio))
            self.pending_audio.clear()
            _lib.projectm_pcm_add_int16(
                self.handle, data, len(data) // 4, PROJECTM_STEREO
            )

        # Render Scale: projectM draws into a smaller (or larger)
        # offscreen buffer, which is then scaled into the GLArea's.
        if self.render_scale != 1.0:
            target = self.ensure_offscreen(*self.render_size(width, height))
        else:
            self.free_offscreen()
            target = framebuffer

        self.render_projectm_into(target)

        if target != framebuffer:
            _, _, render_width, render_height = self.offscreen
            _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, target)
            _gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, framebuffer)
            _gl.glBlitFramebuffer(
                0, 0, render_width, render_height, 0, 0, width, height,
                GL_COLOR_BUFFER_BIT, GL_LINEAR
            )

        # MilkDrop never used alpha and some presets leave it at 0,
        # which GTK would composite as transparent - force opaque.
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)
        _gl.glColorMask(0, 0, 0, 1)
        _gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        _gl.glClear(GL_COLOR_BUFFER_BIT)
        _gl.glColorMask(1, 1, 1, 1)

        if self.freeze_pending:
            self.freeze_pending = False
            self.store_frozen_frame(framebuffer, width, height)

        if self.brightness < 1.0:
            self.apply_brightness(framebuffer, width, height)

        if self.on_colors is not None:
            now = time.monotonic()
            if now - self.last_color_sample >= self.color_sample_interval:
                self.last_color_sample = now
                if self.colors_wanted is None or self.colors_wanted():
                    self.sample_colors(framebuffer, width, height)

    # --- detached rendering (mirrors while the main window is hidden) ---

    def frames_stalled(self):
        """True when this widget's window has stopped getting frames:
        minimized or covered. Read from the frame clock itself (no tick
        for 100 ms, 6 frames at 60 Hz) rather than the window's
        suspended state, which GNOME only reports seconds later."""

        return (
            self.handle is not None
            and self.get_mapped()
            and time.monotonic() - self.last_tick > 0.1
        )

    def render_detached(self, force=False):
        """Draw the next frame without the GLArea's own window and
        return it as a Gdk.Texture (or None). For mirror windows while
        the main window is hidden: GTK only re-renders a GLArea when
        its own window paints, so the WidgetPaintable mirrors normally
        show would freeze. Same size as the widget, so a mirror looks
        just as it does otherwise. `force` skips the frame-due check
        (the first frame after switching, which also shows a paused
        frame)."""

        if not self.handle or not self.size_known or not self.get_realized():
            return None

        scale = self.get_scale_factor()
        width, height = self.get_width() * scale, self.get_height() * scale

        if width <= 0 or height <= 0:
            return None

        now = time.monotonic()

        if not force:
            # Several mirrors (on different clocks) may each ask in the
            # same frame; with no Frame Rate cap that would render once
            # per mirror.
            if now - self.last_detached_time < 1 / 240:
                return self.detached_texture

        # GTK hasn't let go of the last few frames yet (it shouldn't hold
        # more than two or three): keep showing the latest.
        if self.detached_in_use >= 4:
            return self.detached_texture

        self.make_current()
        self.delete_done_fences()

        if self.detached_stage is None or self.detached_stage[2:] != (width, height):
            self.detached_stage = self.free_buffer(self.detached_stage)
            self.detached_stage = self.make_buffer(width, height)

        export = None

        while self.detached_free:
            candidate = self.detached_free.pop()

            if candidate[2:] == (width, height):
                export = candidate
                break

            self.free_buffer(candidate)

        if export is None:
            export = self.make_buffer(width, height)

        _gl.glViewport(0, 0, width, height)
        self.draw_frame(self.detached_stage[0], width, height)

        # GL images are bottom-up; a GLArea flips its own when drawing,
        # a plain texture isn't, so flip while copying out.
        _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, self.detached_stage[0])
        _gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, export[0])
        _gl.glBlitFramebuffer(
            0, 0, width, height, 0, height, width, 0,
            GL_COLOR_BUFFER_BIT, GL_NEAREST
        )
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, 0)

        builder = Gdk.GLTextureBuilder()
        builder.set_context(self.get_context())
        builder.set_id(export[1])
        builder.set_width(width)
        builder.set_height(height)
        # GTK draws with its own GL context: hand it a fence so it waits
        # for this frame, rather than blocking here with glFinish.
        fence = _gl.glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0)
        if fence:
            builder.set_sync(fence)
        _gl.glFlush()

        self.detached_in_use += 1
        # GDK wants non-NULL data with a release callback, but PyGObject
        # hands the callback None, so the closure carries the id.
        texture_id = export[1]
        self.detached_out[texture_id] = (export, fence)
        self.detached_texture = builder.build(
            lambda *args: self.release_detached(texture_id), texture_id
        )
        self.detached_serial += 1
        self.last_detached_time = now

        return self.detached_texture

    def release_detached(self, texture_id):

        # GTK is done with this frame's texture. Called from wherever
        # GTK drops it, so just queue the buffer for reuse - deleting
        # needs the context current (render_detached / free_detached).
        def give_back():
            export, fence = self.detached_out.pop(texture_id, (None, None))
            self.detached_in_use = max(0, self.detached_in_use - 1)
            if self.handle:
                if export is not None:
                    self.detached_free.append(export)
                if fence:
                    self.detached_done_fences.append(fence)
            return False

        GLib.idle_add(give_back)

    def delete_done_fences(self):

        # Context is current. GDK waits on a frame's fence but leaves
        # deleting it to us, once it has let go of that frame.
        while self.detached_done_fences:
            _gl.glDeleteSync(self.detached_done_fences.pop())

    def end_detached(self):
        """Back to normal rendering (the main window is visible again):
        drop the latest frame and the stage buffer."""

        if self.detached_texture is None and self.detached_stage is None:
            return

        self.detached_texture = None

        if self.get_realized():
            self.make_current()
            self.delete_done_fences()
            self.detached_stage = self.free_buffer(self.detached_stage)

            while self.detached_free:
                self.free_buffer(self.detached_free.pop())

        # The GLArea's own buffer still holds the frame from before it
        # was hidden; draw a fresh one.
        self.queue_render()

    def free_detached(self):

        # Context is current (on_unrealize).
        self.delete_done_fences()
        self.detached_texture = None
        self.detached_stage = self.free_buffer(self.detached_stage)

        while self.detached_free:
            self.free_buffer(self.detached_free.pop())

    # --- pause ----------------------------------------------------------

    def set_paused(self, paused):

        paused = bool(paused)

        if paused == self.paused:
            return

        self.paused = paused
        self.pending_audio.clear()

        if paused:
            # Render one more frame normally and keep it.
            self.freeze_pending = True
        else:
            self.freeze_pending = False
            self.last_frame_time = None

        self.queue_render()

    def sample_colors(self, framebuffer, width, height):

        size = 32

        if self.color_sample is None:
            self.color_sample = self.make_buffer(size, size)

        _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer)
        _gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, self.color_sample[0])
        _gl.glBlitFramebuffer(
            0, 0, width, height, 0, 0, size, size, GL_COLOR_BUFFER_BIT, GL_LINEAR
        )
        _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, self.color_sample[0])

        pixels = (ctypes.c_ubyte * (size * size * 4))()
        _gl.glReadPixels(0, 0, size, size, GL_RGBA, GL_UNSIGNED_BYTE, pixels)
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)

        callback = self.on_colors
        data = bytes(pixels)
        GLib.idle_add(lambda: callback(data) and False)

    def store_frozen_frame(self, framebuffer, width, height):

        self.frozen = self.free_buffer(self.frozen)
        self.frozen = self.make_buffer(width, height)

        _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer)
        _gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, self.frozen[0])
        _gl.glBlitFramebuffer(
            0, 0, width, height, 0, 0, width, height, GL_COLOR_BUFFER_BIT, GL_LINEAR
        )
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)

    def draw_frozen_frame(self, width, height):

        target = ctypes.c_int(0)
        _gl.glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, ctypes.byref(target))

        framebuffer, _, frozen_width, frozen_height = self.frozen
        _gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer)
        _gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, target.value)
        _gl.glBlitFramebuffer(
            0, 0, frozen_width, frozen_height, 0, 0, width, height,
            GL_COLOR_BUFFER_BIT, GL_LINEAR
        )
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, target.value)

        if self.brightness < 1.0:
            self.apply_brightness(target.value, width, height)

    # --- brightness -----------------------------------------------------

    def apply_brightness(self, framebuffer, width, height):
        """Blend a translucent black quad over the frame: the
        Brightness setting, for presets that flash too brightly."""

        if self.brightness_program is None:
            self.brightness_program = self.build_brightness_program()

        if self.brightness_program is False:
            return

        program, location, vao = self.brightness_program
        blending = _gl.glIsEnabled(GL_BLEND)

        _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)
        _gl.glViewport(0, 0, width, height)
        _gl.glBindVertexArray(vao)
        _gl.glUseProgram(program)
        _gl.glUniform4f(location, 0.0, 0.0, 0.0, 1.0 - self.brightness)
        _gl.glEnable(GL_BLEND)

        # The alpha channel has to stay 1 - the same opaque-forcing
        # reason as the glClear pass in on_render.
        _gl.glBlendFuncSeparate(
            GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ZERO, GL_ONE
        )
        _gl.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)

        # Leave GL the way projectM expects to find it.
        _gl.glUseProgram(0)
        if not blending:
            _gl.glDisable(GL_BLEND)

    def build_brightness_program(self):
        """(program, dim_color uniform location, vertex array), or
        False if the shaders fail - Brightness then does nothing
        rather than breaking rendering."""

        def compile_shader(kind, source):
            shader = _gl.glCreateShader(kind)
            text = ctypes.c_char_p(source.encode())
            length = ctypes.c_int(len(text.value))
            _gl.glShaderSource(shader, 1, ctypes.byref(text), ctypes.byref(length))
            _gl.glCompileShader(shader)

            ok = ctypes.c_int(0)
            _gl.glGetShaderiv(shader, GL_COMPILE_STATUS, ctypes.byref(ok))

            if not ok.value:
                print("projectM: brightness shader:", self.shader_log(shader))
                _gl.glDeleteShader(shader)
                return 0

            return shader

        vertex = compile_shader(GL_VERTEX_SHADER, BRIGHTNESS_VERTEX_SOURCE)

        if not vertex:
            return False

        fragment = compile_shader(GL_FRAGMENT_SHADER, BRIGHTNESS_FRAGMENT_SOURCE)

        if not fragment:
            _gl.glDeleteShader(vertex)
            return False

        program = _gl.glCreateProgram()
        _gl.glAttachShader(program, vertex)
        _gl.glAttachShader(program, fragment)
        _gl.glLinkProgram(program)
        _gl.glDeleteShader(vertex)
        _gl.glDeleteShader(fragment)

        ok = ctypes.c_int(0)
        _gl.glGetProgramiv(program, GL_LINK_STATUS, ctypes.byref(ok))

        if not ok.value:
            print("projectM: brightness program:", self.shader_log(program, linked=True))
            _gl.glDeleteProgram(program)
            return False

        vao = ctypes.c_uint(0)
        _gl.glGenVertexArrays(1, ctypes.byref(vao))

        return (program, _gl.glGetUniformLocation(program, b"dim_color"), vao.value)

    @staticmethod
    def shader_log(shader, linked=False):
        """The info log of a shader (or a linked program)."""

        length = ctypes.c_size_t(0)
        get_log = (
            _gl.glGetProgramInfoLog if linked else _gl.glGetShaderInfoLog
        )
        get_log(shader, 0, ctypes.byref(length), None)
        log = ctypes.create_string_buffer(max(length.value, 1))
        get_log(shader, length.value, None, log)

        return log.value.decode(errors="replace")

    def free_brightness_program(self, resources):

        if resources:
            program, _, vao = resources
            _gl.glDeleteProgram(program)
            _gl.glDeleteVertexArrays(1, ctypes.byref(ctypes.c_uint(vao)))

        return None

    def render_projectm_into(self, framebuffer):

        # projectM 4.1.x always draws to framebuffer 0 unless patched
        # (flatpak/projectm-4.1.8-render-to-bound-fbo.patch makes it use
        # whatever is bound); newer versions take the target explicitly.
        if hasattr(_lib, "projectm_opengl_render_frame_fbo"):
            _lib.projectm_opengl_render_frame_fbo(self.handle, framebuffer)
        else:
            _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)
            _lib.projectm_opengl_render_frame(self.handle)

    def ensure_offscreen(self, width, height):

        if self.offscreen is not None and self.offscreen[2:] == (width, height):
            return self.offscreen[0]

        self.free_offscreen()
        self.offscreen = self.make_buffer(width, height)

        return self.offscreen[0]

    def make_buffer(self, width, height):
        """A framebuffer with an RGBA texture: (framebuffer, texture, w, h)."""

        texture = ctypes.c_uint(0)
        _gl.glGenTextures(1, ctypes.byref(texture))
        _gl.glBindTexture(GL_TEXTURE_2D, texture.value)
        _gl.glTexImage2D(
            GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0,
            GL_RGBA, GL_UNSIGNED_BYTE, None
        )
        _gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        _gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        _gl.glBindTexture(GL_TEXTURE_2D, 0)

        framebuffer = ctypes.c_uint(0)
        _gl.glGenFramebuffers(1, ctypes.byref(framebuffer))
        _gl.glBindFramebuffer(GL_FRAMEBUFFER, framebuffer.value)
        _gl.glFramebufferTexture2D(
            GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture.value, 0
        )

        return (framebuffer.value, texture.value, width, height)

    def free_offscreen(self):

        self.offscreen = self.free_buffer(self.offscreen)

    def free_buffer(self, buffer):

        if buffer is not None:
            framebuffer, texture, _, _ = buffer
            _gl.glDeleteFramebuffers(1, ctypes.byref(ctypes.c_uint(framebuffer)))
            _gl.glDeleteTextures(1, ctypes.byref(ctypes.c_uint(texture)))

        return None

    # --- settings -------------------------------------------------------

    def apply_settings(self):

        if not self.handle:
            return

        _lib.projectm_set_mesh_size(self.handle, *self.mesh_size)
        _lib.projectm_set_fps(self.handle, self.frame_rate_cap or 60)
        _lib.projectm_set_soft_cut_duration(self.handle, self.transition_seconds)

        if self.size_known:
            scale = self.get_scale_factor()
            _lib.projectm_set_window_size(
                self.handle,
                *self.render_size(self.get_width() * scale, self.get_height() * scale)
            )

        # Beat cuts: projectM asks for a switch (on_preset_switch_
        # requested) when the volume jumps by more than the threshold
        # and the preset has shown for at least beat_min_seconds. With
        # them off, projectM is locked and never asks - Melange's
        # PresetManager does all switching.
        if self.beat_cuts_enabled:
            _lib.projectm_set_preset_duration(self.handle, NEVER_SECONDS)
            _lib.projectm_set_hard_cut_sensitivity(self.handle, self.beat_threshold)
            _lib.projectm_set_hard_cut_duration(self.handle, self.beat_min_seconds)
            _lib.projectm_set_hard_cut_enabled(self.handle, True)
            _lib.projectm_set_preset_locked(self.handle, False)
        else:
            _lib.projectm_set_hard_cut_enabled(self.handle, False)
            _lib.projectm_set_preset_locked(self.handle, True)

    def set_sensitivity(self, gain):

        self.sensitivity = max(0.0, float(gain))

    def set_reactivity(self, reactivity):

        self.reactivity = min(3.0, max(0.25, float(reactivity)))
        self.log_gain_average = 0.0

    def set_mesh_size(self, width):

        # Same 4:3 shape the Mesh Size setting always used.
        width = max(8, int(width))
        self.mesh_size = (width, max(6, round(width * 0.75)))
        self.apply_settings()

    def set_frame_rate_cap(self, fps):

        self.frame_rate_cap = max(0, int(fps))
        self.last_frame_time = None
        self.apply_settings()

    def set_render_scale(self, scale):

        self.render_scale = max(0.1, float(scale))
        self.apply_settings()
        self.queue_render()

    def set_brightness(self, brightness):

        # Dimming happens in on_render (see apply_brightness), so all
        # this needs to do is store the value and ask for a frame.
        self.brightness = min(1.0, max(0.05, float(brightness)))
        self.queue_render()

    def set_beat_cuts(self, enabled=None, threshold=None, min_seconds=None):

        if enabled is not None:
            self.beat_cuts_enabled = bool(enabled)
        if threshold is not None:
            self.beat_threshold = float(threshold)
        if min_seconds is not None:
            self.beat_min_seconds = float(min_seconds)

        self.apply_settings()

    def on_preset_switch_requested(self, is_hard_cut, user_data):

        # Only beat (hard) cuts are expected - timed switching is set to
        # never happen. Called from inside the render call.
        if is_hard_cut and self.on_beat:
            GLib.idle_add(lambda: (self.on_beat(), False)[1])

    def scaled_audio(self, data):
        """data with Sensitivity and Reactivity applied (S16 stereo)."""

        if self.sensitivity == 1.0 and self.reactivity == 1.0:
            return data

        samples = array.array("h")
        samples.frombytes(data[:len(data) - len(data) % 2])
        if not samples:
            return data

        gain = self.sensitivity * self.reactivity_gain(samples)
        if gain == 1.0:
            return samples.tobytes()

        if max(samples) * gain > 32767 or min(samples) * gain < -32768:
            scaled = (max(-32768, min(32767, int(s * gain))) for s in samples)
        else:
            scaled = map(int, map(gain.__mul__, samples))

        return array.array("h", scaled).tobytes()

    def reactivity_gain(self, samples):
        """Gain for this frame's audio: (bass level / its ~4 s average)
        to the power (reactivity - 1), so 1.0 changes nothing.

        The level is measured the way projectM measures bass - the
        summed FFT magnitudes below ~250 Hz of the newest samples - so
        presets' bass ends up near (bass / average) ^ reactivity. (A
        whole-mix loudness barely moves on mastered music, which made
        an earlier version all but inaudible to presets.)"""

        # The newest BASS_FFT_SIZE frames, even when a frame's chunk is
        # shorter (high refresh rates).
        tail = self.reactivity_tail + samples
        self.reactivity_tail = tail[-BASS_FFT_SIZE * 2:]
        level = _bass_level(self.reactivity_tail)
        if level is None:
            return 1.0

        frames = len(samples) // 2
        rate = 0.996 ** (frames / 735)   # ~4 s at any chunk size
        if self.loudness_average <= 0.0:
            self.loudness_average = level
        else:
            self.loudness_average = self.loudness_average * rate + level * (1.0 - rate)

        if self.reactivity == 1.0 or self.loudness_average < 1.0:
            return 1.0

        # Pushing beats up also pushes the gaps between them down, and
        # most presets follow the smoothed level (bass_att), which then
        # barely moves - measured: Reactivity 3x took the median bass
        # presets see from 0.72 to ~0.3. So divide out the gain's own
        # running geometric mean: the typical level stays put and only
        # the beats stand out further.
        log_gain = (self.reactivity - 1.0) * math.log(max(1e-3, level / self.loudness_average))
        self.log_gain_average = self.log_gain_average * rate + log_gain * (1.0 - rate)
        return min(8.0, max(0.12, math.exp(log_gain - self.log_gain_average)))

    # --- audio ----------------------------------------------------------

    def push_audio(self, data):

        if self.paused:
            return

        # Interleaved S16LE stereo, called on the main thread
        # (window.py flush_pending_audio); consumed on the next frame.
        self.pending_audio.extend(data)

        excess = len(self.pending_audio) - MAX_PENDING_AUDIO_BYTES

        if excess > 0:
            del self.pending_audio[:excess + (-excess % 4)]

    # --- presets --------------------------------------------------------

    def load_preset(self, preset, smooth=True):
        """Show this preset - a ZipPreset from the bundled collection or
        a .milk file Path (loaded on the next frame, when the GL context
        is current)."""

        if not isinstance(preset, ZipPreset):
            preset = Path(preset)

        self.requested_preset = (preset, smooth)
        self.queue_render()

    def set_transition_seconds(self, seconds):

        self.transition_seconds = max(0.0, float(seconds))
        self.apply_settings()

    def on_preset_failed(self, filename, message, user_data):

        reason = message.decode(errors="replace") if message else ""

        # projectM only knows a filename for file loads, so report the
        # preset this view was loading instead.
        self.report_failure(self.loading_preset, reason)

    def report_failure(self, preset, reason):

        print(f"projectM: preset failed: {preset}: {reason}")

        # May be called from inside projectM's render call; report it
        # once that has returned.
        if self.on_preset_failed_callback:
            GLib.idle_add(
                lambda: (self.on_preset_failed_callback(preset, reason), False)[1]
            )
