"""Shared colour tokens for charts.py and sequence_diagram.py.

Light-surface subset of the bank-neutral reference palette: fixed-order
categorical hues for party identity, reserved status hues for severity.
Swap these values to adopt a house palette; nothing else needs to change.
"""

SURFACE = "#fcfcfb"
PAGE = "#f9f9f7"
PRIMARY_INK = "#0b0b0b"
SECONDARY_INK = "#52514e"
MUTED_INK = "#898781"
GRIDLINE = "#e1e0d9"
BASELINE = "#c3c2b7"
BORDER = "rgba(11,11,11,0.10)"

STATUS_COLOR = {"good": "#0ca30c", "warning": "#fab219", "critical": "#d03b3b"}

CATEGORICAL = [
    "#2a78d6",  # blue
    "#eb6834",  # orange
    "#1baf7a",  # aqua
    "#eda100",  # yellow
    "#e87ba4",  # magenta
    "#008300",  # green
    "#4a3aa7",  # violet
    "#e34948",  # red
]


def ink_for_background(hex_color: str) -> str:
    """WCAG relative luminance -> readable ink colour (white or near-black)."""
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def linearize(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * linearize(r) + 0.7152 * linearize(g) + 0.0722 * linearize(b)
    return PRIMARY_INK if luminance > 0.42 else "#ffffff"
