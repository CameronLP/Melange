#!/usr/bin/env python3
"""
Per-kind setting descriptors.

Each kind exports a ``<kind>_settings()`` function returning a list of
``Group`` / ``Setting`` objects.  The generic renderer in
``mini_viz_settings.py`` turns those into an ``Adw.PreferencesPage``.
"""

from melange.mini_viz_settings import (
    Group, Toggle, Scale, Choice, Color,
    format_hz, format_percent, format_times, format_px, format_dps,
    collect_saved_attrs,
)

# ---------------------------------------------------------------------------
# Re-exported constants --- keep in sync with aux_window.py                
# ---------------------------------------------------------------------------

# DVD
DVD_TEXT_ICON = "__dvd_text__"
TUX_ICON = "tux-symbolic"
DVD_ICON_CHOICES = [
    (DVD_TEXT_ICON, "DVD Logo"),
    (TUX_ICON, "Tux"),
    ("com.cameronlp.Melange", "Melange Logo"),
    ("starred-symbolic", "Star"),
    ("emote-love-symbolic", "Heart"),
    ("weather-clear-symbolic", "Sun"),
    ("face-smile-symbolic", "Smiley"),
    ("network-wireless-symbolic", "Wireless"),
]

# Common choice lists
FRAME_RATE_CHOICES = [
    (0, "Unlimited"), (60, "60 fps"), (30, "30 fps"),
    (20, "20 fps"), (15, "15 fps"), (10, "10 fps"),
]

BACKGROUND_CHOICES = [
    ("system", "System Theme"),
    ("light", "Light"),
    ("dark", "Dark"),
    ("custom", "Color"),
    ("main", "Main Visualizer"),
    ("transparent", "Transparent"),
]

# Palette choices shared by several kinds
PALETTE_LABELS = [
    ("rainbow", "Rainbow"), ("fire", "Fire"), ("ice", "Ice"),
    ("viridis", "Viridis"), ("magma", "Magma"), ("plasma", "Plasma"),
    ("ocean", "Ocean"), ("sunset", "Sunset"), ("neon", "Neon"),
    ("forest", "Forest"), ("matrix", "Matrix"), ("candy", "Candy"),
    ("grayscale", "Grayscale"),
]

# Gradient choices for kinds that support it
GRADIENT_CHOICES = [("gradient", "Custom")] + PALETTE_LABELS

# Meter / spectrum specific
SPECTRUM_STYLE_CHOICES = [
    ("led", "LED Bars"), ("bars", "Solid Bars"), ("smooth", "Smooth Curve"),
]

SPECTRUM_GRADIENT_CHOICES = [
    ("vertical", "Vertical"), ("lengthwise", "Lengthwise"),
]

SCOPE_GRADIENT_CHOICES = [
    ("lengthwise", "Lengthwise"), ("vertical", "Vertical (Amplitude)"),
]

VU_STYLE_CHOICES = [
    ("bars", "Bars"), ("led", "LED"), ("needle", "Needle"),
]

LED_PEAK_STYLE_CHOICES = [
    ("line", "Line"), ("outline", "Outline"), ("filled", "Filled"),
]

PEAK_HOLD_TINT_CHOICES = [
    ("white", "White"), ("meter", "Meter Color"), ("custom", "Custom"),
    ("main", "Main Visualizer"),
]

PEAK_SCALE_CHOICES = [("db", "Decibels"), ("linear", "Linear")]

TERRAIN_AUTO_ROTATE_CHOICES = [
    ("none", "None"), ("cw", "Clockwise"), ("ccw", "Counter-Clockwise"),
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def frequency_range_group() -> Group:
    """Shared by spectrum / spectrogram / terrain / waterfall."""
    return Group("Frequency Range", [
        Scale(
            attr="freq_min",
            title="Lowest Frequency",
            min=20,
            max=1000,
            step=10,
            format_fn=format_hz,
        ),
        Scale(
            attr="freq_max",
            title="Highest Frequency",
            min=1000,
            max=22050,
            step=50,
            format_fn=format_hz,
        ),
    ])


def _peak_hold_style_visible(w) -> bool:
    """The hold Style (Line/Outline/Filled) only applies to LED-style
    meters; the Peak meter and bar/needle VU have no LED hold marker."""
    if not w.peak_hold:
        return False
    if w.kind == "vu":
        return getattr(w, "vu_style", None) == "led"
    if w.kind == "spectrum":
        return getattr(w, "spectrum_style", None) == "led"
    return False


def peak_hold_group(hold_line_thickness_attr=None) -> Group:
    """Shared by VU / Peak / Spectrum meters."""
    items = [
        Toggle(attr="peak_hold", title="Peak Hold"),
        Choice(
            attr="peak_hold_style",
            title="Style",
            options=LED_PEAK_STYLE_CHOICES,
            visible_when=_peak_hold_style_visible,
            depends_on="peak_hold",
        ),
        Scale(
            attr="peak_hold_seconds",
            title="Hold Time",
            min=0.2,
            max=4.0,
            step=0.1,
            visible_when=lambda w: w.peak_hold,
            depends_on="peak_hold",
        ),
        Choice(
            attr="peak_hold_tint",
            title="Peak Color",
            options=PEAK_HOLD_TINT_CHOICES,
            visible_when=lambda w: w.peak_hold,
            depends_on="peak_hold",
        ),
        Color(
            attr="peak_hold_color",
            title="Custom Color",
            visible_when=lambda w: w.peak_hold and w.peak_hold_tint == "custom",
            depends_on="peak_hold",
        ),
    ]

    if hold_line_thickness_attr:
        items.append(Scale(
            attr=hold_line_thickness_attr,
            title="Hold Line Thickness",
            min=0.5,
            max=3.0,
            step=0.25,
            format_fn=format_times,
            visible_when=lambda w: w.peak_hold,
            depends_on="peak_hold",
        ))

    return Group("Peak Hold", items)


def color_group(gradient_direction_attr=None, gradient_direction_choices=None) -> Group:
    """Shared color palette / style group for bar/line kinds.

    `gradient_direction_attr` optionally names a per-kind attribute (and
    `gradient_direction_choices` its options) for a "Gradient Direction"
    dropdown, shown only while the Color Style is Gradient.
    """
    items = [
        Choice(
            attr="color_style",
            title="Color Style",
            options=[
                ("solid", "Solid"),
                ("classic", "Classic"),
                ("gradient", "Gradient"),
            ],
        ),
        Color(
            attr="color",
            title="Color",
            visible_when=lambda w: (
                w.color_style == "solid"
                or (w.color_style == "classic" and getattr(w, "vu_style", None) == "needle")
            ),
            depends_on="color_style",
        ),
        Choice(
            attr="line_gradient",
            title="Gradient",
            options=GRADIENT_CHOICES,
            visible_when=lambda w: w.color_style == "gradient",
            depends_on="color_style",
        ),
    ]

    if gradient_direction_attr:
        items.append(Choice(
            attr=gradient_direction_attr,
            title="Gradient Direction",
            options=gradient_direction_choices or SPECTRUM_GRADIENT_CHOICES,
            visible_when=lambda w: w.color_style == "gradient",
            depends_on="color_style",
        ))

    items += [
        Color(
            attr="line_color_lo",
            title="Low Color",
            visible_when=lambda w: w.color_style == "gradient" and w.line_gradient == "gradient",
            depends_on="color_style",
        ),
        Color(
            attr="line_color_hi",
            title="High Color",
            visible_when=lambda w: w.color_style == "gradient" and w.line_gradient == "gradient",
            depends_on="color_style",
        ),
        Toggle(
            attr="reverse_colors",
            title="Reverse Colors",
            visible_when=lambda w: w.color_style == "gradient",
            depends_on="color_style",
        ),
        Scale(
            attr="color_sync",
            title="Match Main Visualizer",
            subtitle="Blend colors toward the main visualizer palette",
            min=0.0,
            max=1.0,
            step=0.05,
            format_fn=lambda v: f"{v:.0%}",
        ),
    ]

    return Group("Colors", items)


def palette_colors_group(prefix) -> Group:
    """Palette-based Colors group for spectrogram / terrain / waterfall.

    These kinds color by a heatmap palette rather than the solid/classic/
    gradient line styles, so they share this group (parameterized by the
    per-kind attribute prefix) instead of color_group().
    """
    return Group("Colors", [
        Choice(attr=f"{prefix}_palette", title="Palette", options=GRADIENT_CHOICES),
        Color(
            attr=f"{prefix}_color_lo",
            title="Low Color",
            visible_when=lambda w: getattr(w, f"{prefix}_palette") == "gradient",
            depends_on=f"{prefix}_palette",
        ),
        Color(
            attr=f"{prefix}_color_hi",
            title="High Color",
            visible_when=lambda w: getattr(w, f"{prefix}_palette") == "gradient",
            depends_on=f"{prefix}_palette",
        ),
        Scale(
            attr=f"{prefix}_color_ceiling",
            title="Color Ceiling",
            min=0.5,
            max=2.0,
            step=0.05,
            format_fn=format_times,
        ),
        Toggle(attr="reverse_colors", title="Reverse Colors"),
        Scale(
            attr="color_sync",
            title="Match Main Visualizer",
            subtitle="Blend colors toward the main visualizer palette",
            min=0.0,
            max=1.0,
            step=0.05,
            format_fn=lambda v: f"{v:.0%}",
        ),
    ])


def background_group() -> Group:
    """Background settings (always visible, separate from Colors)."""
    return Group("Background", [
        Choice(
            attr="background_mode",
            title="Background",
            options=BACKGROUND_CHOICES,
            on_change="background_changed",
        ),
        Color(
            attr="background_color",
            title="Background Color",
            visible_when=lambda w: w.background_mode == "custom",
            depends_on="background_mode",
        ),
    ])


def window_group() -> Group:
    """Shared window settings."""
    return Group("Window", [
        Choice(
            attr="frame_rate_cap",
            title="Frame Rate",
            options=FRAME_RATE_CHOICES,
        ),
    ])


# ---------------------------------------------------------------------------
# Per-kind descriptors
# ---------------------------------------------------------------------------

def dvd_settings() -> list:
    return [
        Group("Appearance", [
            Choice(
                attr="icon_name",
                title="Icon",
                options=DVD_ICON_CHOICES,
            ),
            Scale(
                attr="dvd_base_size",
                title="Size",
                min=24,
                max=160,
                step=2,
                format_fn=lambda v: f"{v:.0f}px",
            ),
        ]),
        Group("Motion", [
            Scale(
                attr="dvd_speed_scale",
                title="Speed",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=format_times,
            ),
            Scale(
                attr="dvd_reactivity",
                title="Audio Reactivity",
                min=0.0,
                max=2.5,
                step=0.05,
                format_fn=format_times,
            ),
        ]),
        Group("Audio Effects", [
            Toggle(attr="dvd_beats_enabled", title="React to Beats"),
            Scale(
                attr="dvd_beat_sensitivity",
                title="Beat Sensitivity",
                min=1.05,
                max=2.5,
                step=0.05,
                visible_when=lambda w: w.dvd_beats_enabled,
                depends_on="dvd_beats_enabled",
            ),
        ]),
        background_group(),
        window_group(),
    ]


def oscilloscope_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="scope_time_base",
                title="Time Base",
                subtitle="How much history the trace shows",
                min=256,
                max=2048,
                step=32,
                format_fn=lambda v: f"{v / 44.1:.1f} ms",
            ),
            Toggle(
                attr="scope_trigger",
                title="Trigger",
                subtitle="Show horizontal trigger line",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
            Scale(
                attr="scope_line_width",
                title="Line Width",
                min=0.5,
                max=6.0,
                step=0.1,
                format_fn=format_px,
            ),
        ]),
        color_group(
            gradient_direction_attr="scope_gradient_direction",
            gradient_direction_choices=SCOPE_GRADIENT_CHOICES,
        ),
        background_group(),
        window_group(),
    ]


def xy_scope_settings() -> list:
    return [
        Group("Display", [
            Toggle(
                attr="xy_goniometer",
                title="Goniometer View",
                subtitle="Rotate 45°: mono is vertical, stereo width spreads sideways",
            ),
            Scale(
                attr="xy_line_width",
                title="Line Width",
                min=0.5,
                max=6.0,
                step=0.1,
                format_fn=format_px,
            ),
            Toggle(attr="xy_points", title="Show Points"),
            Toggle(
                attr="xy_curved",
                title="Curved",
                subtitle="Smooth bezier curves",
            ),
            Toggle(
                attr="maintain_aspect_ratio",
                title="Maintain Aspect Ratio",
                subtitle="Keep the plot and the window square",
            ),
            Scale(
                attr="scope_scale_x",
                title="X Scale",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=lambda v: f"{v:.2f}x",
            ),
            Scale(
                attr="scope_scale_y",
                title="Y Scale",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=lambda v: f"{v:.2f}x",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
        ]),
        color_group(),
        background_group(),
        window_group(),
    ]


def vectorscope_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="vector_dot_size",
                title="Dot Size",
                min=1.0,
                max=8.0,
                step=0.5,
                format_fn=format_px,
            ),
            Scale(
                attr="vector_persistence",
                title="Persistence",
                min=0.0,
                max=0.95,
                step=0.01,
                format_fn=format_percent,
            ),
            Toggle(
                attr="vector_auto_gain",
                title="Auto Gain",
                subtitle="Keep the cloud a steady size whatever the volume",
            ),
            Toggle(
                attr="maintain_aspect_ratio",
                title="Maintain Aspect Ratio",
                subtitle="Keep the plot and the window square",
            ),
            Scale(
                attr="scope_scale_x",
                title="X Scale",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=lambda v: f"{v:.2f}x",
            ),
            Scale(
                attr="scope_scale_y",
                title="Y Scale",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=lambda v: f"{v:.2f}x",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
        ]),
        color_group(),
        background_group(),
        window_group(),
    ]


def vu_meter_settings() -> list:
    return [
        Group("Display", [
            Choice(
                attr="vu_style",
                title="Style",
                options=VU_STYLE_CHOICES,
            ),
            Scale(
                attr="vu_height_scale",
                title="Height Scale",
                min=0.25,
                max=2.5,
                step=0.05,
                format_fn=format_times,
            ),
            Scale(
                attr="vu_segments",
                title="LED Segments",
                min=4,
                max=30,
                step=1,
                visible_when=lambda w: w.vu_style == "led",
                depends_on="vu_style",
            ),
            Scale(
                attr="vu_yellow_zone",
                title="Yellow Zone",
                subtitle="Threshold for yellow warning",
                min=0.1,
                max=0.9,
                step=0.05,
                visible_when=lambda w: w.vu_style == "led",
                depends_on="vu_style",
            ),
            Scale(
                attr="vu_red_zone",
                title="Red Zone",
                subtitle="Threshold for red clipping",
                min=0.2,
                max=0.98,
                step=0.05,
                visible_when=lambda w: w.vu_style == "led",
                depends_on="vu_style",
            ),
            Scale(
                attr="decay",
                title="Decay",
                min=0.5,
                max=0.98,
                step=0.01,
                format_fn=lambda v: f"{v:.2f}",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
        ]),
        color_group(),
        peak_hold_group(hold_line_thickness_attr="vu_led_thickness"),
        background_group(),
        window_group(),
    ]


def peak_meter_settings() -> list:
    return [
        Group("Display", [
            Choice(
                attr="peak_scale",
                title="Scale",
                options=PEAK_SCALE_CHOICES,
                subtitle="Decibels spread out quiet levels; Linear is raw amplitude",
            ),
            Scale(
                attr="decay",
                title="Decay",
                min=0.5,
                max=0.98,
                step=0.01,
                format_fn=lambda v: f"{v:.2f}",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
        ]),
        color_group(),
        peak_hold_group(hold_line_thickness_attr="peak_line_thickness"),
        background_group(),
        window_group(),
    ]


def spectrum_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="num_bars",
                title="Bars",
                min=4,
                max=64,
                step=1,
            ),
            Choice(
                attr="spectrum_style",
                title="Style",
                options=SPECTRUM_STYLE_CHOICES,
            ),
            Scale(
                attr="spectrum_led_segments",
                title="LED Segments",
                min=4,
                max=64,
                step=2,
                visible_when=lambda w: w.spectrum_style == "led",
                depends_on="spectrum_style",
            ),
            Scale(
                attr="spectrum_yellow_zone",
                title="Yellow Zone",
                subtitle="Threshold for yellow warning",
                min=0.1,
                max=0.9,
                step=0.05,
                visible_when=lambda w: w.spectrum_style == "led",
                depends_on="spectrum_style",
            ),
            Scale(
                attr="spectrum_red_zone",
                title="Red Zone",
                subtitle="Threshold for red clipping",
                min=0.2,
                max=0.98,
                step=0.05,
                visible_when=lambda w: w.spectrum_style == "led",
                depends_on="spectrum_style",
            ),
            Scale(
                attr="spectrum_height_scale",
                title="Height Scale",
                min=0.25,
                max=2.5,
                step=0.05,
                format_fn=format_times,
            ),
            Scale(
                attr="decay",
                title="Decay",
                min=0.5,
                max=0.98,
                step=0.01,
                format_fn=lambda v: f"{v:.2f}",
            ),
            Toggle(attr="show_labels", title="Show Labels"),
            Toggle(attr="mirror_reflection", title="Mirror Reflection"),
        ]),
        color_group(gradient_direction_attr="spectrum_gradient_direction"),
        peak_hold_group(hold_line_thickness_attr="spectrum_led_thickness"),
        background_group(),
        window_group(),
    ]


def spectrogram_settings() -> list:
    return [
        Group("Display", [
            Choice(
                attr="spectrogram_vertical",
                title="Orientation",
                options=[(True, "Vertical"), (False, "Horizontal")],
            ),
            Scale(
                attr="spectrogram_speed",
                title="Scroll Speed",
                min=1,
                max=10,
                step=1,
                format_fn=lambda v: f"{v:.0f}x",
            ),
            Scale(
                attr="num_bars",
                title="Frequency Bins",
                min=4,
                max=64,
                step=1,
            ),
            Toggle(attr="show_labels", title="Show Labels"),
        ]),
        palette_colors_group("spectrogram"),
        frequency_range_group(),
        background_group(),
        window_group(),
    ]


def terrain_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="num_bars",
                title="Ridge Points",
                min=4,
                max=64,
                step=1,
            ),
            Scale(
                attr="terrain_zoom",
                title="Zoom",
                min=0.25,
                max=4.0,
                step=0.05,
                format_fn=format_times,
            ),
            Toggle(attr="terrain_show_axes", title="Show Axes"),
            Toggle(attr="terrain_auto_rotate", title="Auto-Rotate"),
            Scale(
                attr="terrain_rotate_speed",
                title="Rotate Speed",
                min=1,
                max=60,
                step=1,
                format_fn=format_dps,
                visible_when=lambda w: w.terrain_auto_rotate,
                depends_on="terrain_auto_rotate",
            ),
            Choice(
                attr="terrain_rotate_direction",
                title="Rotate Direction",
                options=[(1, "Clockwise"), (-1, "Counter-Clockwise")],
                visible_when=lambda w: w.terrain_auto_rotate,
                depends_on="terrain_auto_rotate",
            ),
        ]),
        palette_colors_group("terrain"),
        frequency_range_group(),
        background_group(),
        window_group(),
    ]


def waterfall_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="num_bars",
                title="Frequency Bins",
                min=4,
                max=64,
                step=1,
            ),
            Scale(
                attr="waterfall_zoom",
                title="Zoom",
                min=0.25,
                max=4.0,
                step=0.05,
                format_fn=format_times,
            ),
            Toggle(attr="waterfall_show_axes", title="Show Axes"),
            Scale(
                attr="waterfall_height_scale",
                title="Height Scale",
                min=0.0,
                max=2.0,
                step=0.05,
                format_fn=format_times,
            ),
            Toggle(attr="waterfall_textured", title="Textured"),
            Toggle(attr="waterfall_auto_rotate", title="Auto-Rotate"),
            Scale(
                attr="waterfall_rotate_speed",
                title="Rotate Speed",
                min=1,
                max=60,
                step=1,
                format_fn=format_dps,
                visible_when=lambda w: w.waterfall_auto_rotate,
                depends_on="waterfall_auto_rotate",
            ),
            Choice(
                attr="waterfall_rotate_direction",
                title="Rotate Direction",
                options=[(1, "Clockwise"), (-1, "Counter-Clockwise")],
                visible_when=lambda w: w.waterfall_auto_rotate,
                depends_on="waterfall_auto_rotate",
            ),
        ]),
        palette_colors_group("waterfall"),
        frequency_range_group(),
        background_group(),
        window_group(),
    ]


def pipes_settings() -> list:
    return [
        Group("Display", [
            Scale(
                attr="pipes_max_pipes",
                title="Max Pipes",
                min=1,
                max=8,
                step=1,
            ),
            Scale(
                attr="pipes_base_width",
                title="Tube Width",
                min=1.0,
                max=16.0,
                step=0.5,
                format_fn=format_px,
            ),
            Scale(
                attr="pipes_speed_scale",
                title="Speed",
                min=0.25,
                max=3.0,
                step=0.05,
                format_fn=format_times,
            ),
            Scale(
                attr="pipes_reactivity",
                title="Audio Reactivity",
                min=0.0,
                max=2.5,
                step=0.05,
                format_fn=format_times,
            ),
            Toggle(attr="pipes_fade_enabled", title="Fade on Reset"),
            Scale(
                attr="pipes_fade_seconds",
                title="Fade Time",
                min=0.0,
                max=5.0,
                step=0.1,
                format_fn=lambda v: f"{v:.1f}s",
                visible_when=lambda w: w.pipes_fade_enabled,
                depends_on="pipes_fade_enabled",
            ),
            Toggle(
                attr="pipes_auto_rotate",
                title="Auto-Rotate",
            ),
            Scale(
                attr="pipes_rotate_speed",
                title="Rotate Speed",
                min=1,
                max=60,
                step=1,
                format_fn=format_dps,
                visible_when=lambda w: w.pipes_auto_rotate,
                depends_on="pipes_auto_rotate",
            ),
            Choice(
                attr="pipes_rotate_direction",
                title="Rotate Direction",
                options=[(1, "Clockwise"), (-1, "Counter-Clockwise")],
                visible_when=lambda w: w.pipes_auto_rotate,
                depends_on="pipes_auto_rotate",
            ),
            Toggle(
                attr="pipes_beats_enabled",
                title="React to Beats",
                subtitle="Spawn burst of pipes on beat",
            ),
            Scale(
                attr="pipes_beat_sensitivity",
                title="Beat Sensitivity",
                min=1.05,
                max=2.5,
                step=0.05,
                visible_when=lambda w: w.pipes_beats_enabled,
                depends_on="pipes_beats_enabled",
            ),
            Toggle(
                attr="pipes_beat_rotation_enabled",
                title="Beat Rotation",
                visible_when=lambda w: w.pipes_beats_enabled,
                depends_on="pipes_beats_enabled",
            ),
            Toggle(
                attr="pipes_beat_zoom_enabled",
                title="Beat Zoom",
                visible_when=lambda w: w.pipes_beats_enabled,
                depends_on="pipes_beats_enabled",
            ),
            Toggle(
                attr="pipes_pulse_width",
                title="Pulse Width",
                subtitle="Tube width reacts to audio",
            ),
            Toggle(attr="pipes_pulse_color", title="Pulse Color"),
            Toggle(
                attr="pipes_tube_shading",
                title="Tube Shading",
                subtitle="Pseudo-3D glossy highlight",
            ),
            Toggle(attr="pipes_show_grid", title="Show Grid"),
        ]),
        Group("Colors", [
            Color(attr="pipes_band_colors", index=0, title="Bass Color"),
            Color(attr="pipes_band_colors", index=1, title="Low Mid Color"),
            Color(attr="pipes_band_colors", index=2, title="High Mid Color"),
            Color(attr="pipes_band_colors", index=3, title="Treble Color"),
        ]),
        background_group(),
        window_group(),
    ]


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

KIND_REGISTRY = {
    "dvd": dvd_settings,
    "oscilloscope": oscilloscope_settings,
    "xy": xy_scope_settings,
    "vectorscope": vectorscope_settings,
    "vu": vu_meter_settings,
    "peak": peak_meter_settings,
    "spectrum": spectrum_settings,
    "spectrogram": spectrogram_settings,
    "terrain": terrain_settings,
    "waterfall": waterfall_settings,
    "pipes": pipes_settings,
}

# Attrs that persist per kind but have no descriptor row. This is the
# single source of truth for what gets saved: every saved attr must be
# either in a descriptor (collected below) or listed here.
HIDDEN_ATTRS = [
    # 3D camera state, changed by drag/scroll/reset-view, not a settings row.
    "terrain_azimuth", "terrain_elevation", "terrain_pan_x", "terrain_pan_y",
    "waterfall_azimuth", "waterfall_elevation", "waterfall_pan_x", "waterfall_pan_y",
    "pipes_azimuth", "pipes_elevation", "pipes_pan_x", "pipes_pan_y",
    "pipes_zoom",
    # Window-level state without a descriptor row.
    "compact_mode",
    "view_hint_shown",
    # Derived from the main window's "Main Viz Style" dropdown.
    "main_bg_plain",
]

# Convenience export for wiring up in aux_window.py. Derived from the
# descriptors so a new setting can't silently stop being saved, and the
# hidden list above so camera/window state still persists.
SAVED_SETTINGS = collect_saved_attrs(KIND_REGISTRY) + HIDDEN_ATTRS

# Legacy migration map: old attr -> new attr
LEGACY_ATTR_MAP = {
    "vu_peak_hold": "peak_hold",
    "spectrum_peak_hold": "peak_hold",
    "vu_peak_hold_style": "peak_hold_style",
    "spectrum_peak_hold_style": "peak_hold_style",
}
