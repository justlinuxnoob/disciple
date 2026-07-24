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
    return "\n".join(
        f"@define-color disciple_{name} {value};"
        for name, value in palette.items()
    )
