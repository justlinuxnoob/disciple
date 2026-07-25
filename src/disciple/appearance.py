"""Warm semantic palettes selected through Libadwaita's style manager."""

from __future__ import annotations


def color_scheme_name(preference: str) -> str:
    return {
        "light": "force-light",
        "dark": "force-dark",
    }.get(preference, "default")


LIGHT_PALETTE = {
    "bg": "#F7F5F2",
    "sidebar": "#EEEAE3",
    "surface": "#FFFEFC",
    "text": "#2F2A25",
    "muted": "#746E66",
    "border": "#DDD8CF",
    "accent": "#C76345",
    "accent_soft": "#F3E2DA",
    "error_bg": "#F7E1DE",
    "error_text": "#8F3028",
    "danger": "#A33E32",
}

DARK_PALETTE = {
    "bg": "#211F1C",
    "sidebar": "#292622",
    "surface": "#302D28",
    "text": "#F0EBE4",
    "muted": "#B8AFA5",
    "border": "#4A443D",
    "accent": "#E18465",
    "accent_soft": "#4B3028",
    "error_bg": "#4B2928",
    "error_text": "#FFB8AE",
    "danger": "#F09A8D",
}


def css_palette(*, dark: bool) -> str:
    palette = DARK_PALETTE if dark else LIGHT_PALETTE
    lines = [
        f"@define-color disciple_{name} {value};"
        for name, value in palette.items()
    ]
    # Recolor Libadwaita's standard widgets (suggested buttons, switches,
    # checks, selections) to the warm accent instead of the default blue.
    accent_fg = "#FFFFFF" if not dark else "#2B1A13"
    lines.extend(
        [
            f"@define-color accent_bg_color {palette['accent']};",
            f"@define-color accent_fg_color {accent_fg};",
            f"@define-color accent_color {palette['accent']};",
            f"@define-color destructive_bg_color {palette['danger']};",
            f"@define-color destructive_fg_color {accent_fg};",
            f"@define-color destructive_color {palette['danger']};",
            f"@define-color window_bg_color {palette['bg']};",
            f"@define-color window_fg_color {palette['text']};",
            # Large view containers share the base background so panes read
            # as one surface; cards and message bubbles use the elevated
            # colour to stand out.
            f"@define-color view_bg_color {palette['bg']};",
            f"@define-color view_fg_color {palette['text']};",
            f"@define-color card_bg_color {palette['surface']};",
            f"@define-color card_fg_color {palette['text']};",
            f"@define-color dialog_bg_color {palette['bg']};",
            f"@define-color dialog_fg_color {palette['text']};",
            f"@define-color popover_bg_color {palette['surface']};",
            f"@define-color popover_fg_color {palette['text']};",
            f"@define-color headerbar_bg_color {palette['bg']};",
            f"@define-color headerbar_fg_color {palette['text']};",
            # Split-view sidebar backdrops match our warm sidebar colour so
            # no default grey shows through around inset panels.
            f"@define-color sidebar_bg_color {palette['sidebar']};",
            f"@define-color sidebar_fg_color {palette['text']};",
            f"@define-color secondary_sidebar_bg_color {palette['sidebar']};",
            f"@define-color secondary_sidebar_fg_color {palette['text']};",
        ]
    )
    return "\n".join(lines)
