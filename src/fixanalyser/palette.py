"""Shared colour tokens for the sequence diagram.

A restrained, low-chroma palette in keeping with an institutional-bank
report: deep, desaturated hues for party identity rather than bright
consumer-app colours, cool neutral ink/surface tones, and muted status
colours for severity. Swap these values to adopt a house palette; nothing
else needs to change.
"""

SURFACE = "#ffffff"
PAGE = "#f4f6f8"
PRIMARY_INK = "#101a24"
SECONDARY_INK = "#3c4a5c"
MUTED_INK = "#6b7688"
GRIDLINE = "#dde2e8"
BASELINE = "#b7c0cc"
BORDER = "rgba(16,26,36,0.12)"

STATUS_COLOR = {"good": "#1e6b38", "warning": "#93650a", "critical": "#9c2f2f"}

CATEGORICAL = [
    "#1f3a5f",  # navy
    "#5c2a2e",  # oxblood
    "#2f4f3f",  # forest
    "#37536b",  # steel
    "#6b5423",  # bronze
    "#463a54",  # aubergine
    "#4a4038",  # walnut
    "#454545",  # charcoal
]


def ink_for_background(hex_color: str) -> str:
    """WCAG relative luminance -> readable ink colour (white or near-black)."""
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def linearize(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * linearize(r) + 0.7152 * linearize(g) + 0.0722 * linearize(b)
    return PRIMARY_INK if luminance > 0.42 else "#ffffff"
