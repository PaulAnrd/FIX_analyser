"""Render the time-ordered flow as a UML-style sequence diagram, one lane per
SenderCompID/TargetCompID. Pure stdlib SVG string-building -- no plotting
library involved, so this stays crisp at any zoom level inside the HTML report.
"""

from __future__ import annotations

from xml.sax.saxutils import escape as xml_escape

from fixanalyser.config import Settings
from fixanalyser.models import FixMessage
from fixanalyser.palette import CATEGORICAL, GRIDLINE, MUTED_INK, SECONDARY_INK, STATUS_COLOR
from fixanalyser.palette import ink_for_background
from fixanalyser.severity import classify

LANE_WIDTH = 176
LEFT_MARGIN = 132
HEADER_HEIGHT = 40
ROW_HEIGHT = 72
TOP_PAD = 16
BOTTOM_PAD = 24
RIGHT_PAD = 24
OVERFLOW_COLOR = "#c3c2b7"


def _party_order(messages: list[FixMessage]) -> list[str]:
    seen: list[str] = []
    for msg in messages:
        for comp_id in (msg.sender, msg.target):
            if comp_id and comp_id not in seen:
                seen.append(comp_id)
    return seen


def _lane_color(index: int) -> str:
    if index < len(CATEGORICAL):
        return CATEGORICAL[index]
    return OVERFLOW_COLOR


def _summarize(msg: FixMessage, settings: Settings) -> str:
    parts: list[str] = []
    symbol = msg.get(55)
    if symbol:
        parts.append(symbol)
    side = msg.get(54)
    if side:
        parts.append(settings.enum_name("side", side))
    qty = msg.get(38) or msg.get(14)
    if qty:
        try:
            qty = f"{int(qty):,}"
        except ValueError:
            pass
        parts.append(qty)
    price = msg.get(44) or msg.get(6)
    if price:
        parts.append(f"@ {price}")
    exec_type = msg.get(150)
    if exec_type:
        parts.append(settings.enum_name("exectype", exec_type))
    elif msg.get(39):
        parts.append(settings.enum_name("ordstatus", msg.get(39)))
    return " ".join(parts)


def build_sequence_diagram_svg(messages: list[FixMessage], settings: Settings) -> str:
    if not messages:
        return "<p>No messages to diagram.</p>"

    parties = _party_order(messages)
    party_x = {
        party: LEFT_MARGIN + LANE_WIDTH * i + LANE_WIDTH / 2 for i, party in enumerate(parties)
    }
    width = LEFT_MARGIN + LANE_WIDTH * len(parties) + RIGHT_PAD
    height = TOP_PAD + HEADER_HEIGHT + ROW_HEIGHT * len(messages) + BOTTOM_PAD

    svg: list[str] = []
    svg.append(
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'xmlns="http://www.w3.org/2000/svg" font-family="system-ui,-apple-system,\'Segoe UI\',sans-serif" '
        f'role="img" aria-label="Sequence diagram of the FIX message flow">'
    )
    svg.append(
        "<defs><marker id='arrowhead' viewBox='0 0 10 10' refX='9' refY='5' "
        "markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
        f"<path d='M0,0 L10,5 L0,10 z' fill='{SECONDARY_INK}'/></marker></defs>"
    )

    lane_bottom = height - BOTTOM_PAD
    for i, party in enumerate(parties):
        x_center = party_x[party]
        color = _lane_color(i)
        svg.append(
            f'<line x1="{x_center}" y1="{TOP_PAD + HEADER_HEIGHT}" x2="{x_center}" '
            f'y2="{lane_bottom}" stroke="{GRIDLINE}" stroke-width="1" stroke-dasharray="2,4" />'
        )
        box_x = LEFT_MARGIN + LANE_WIDTH * i + 4
        svg.append(
            f'<rect x="{box_x}" y="{TOP_PAD}" width="{LANE_WIDTH - 8}" height="{HEADER_HEIGHT}" '
            f'rx="6" fill="{color}" />'
        )
        label = xml_escape(settings.party_name(party))
        svg.append(
            f'<text x="{x_center}" y="{TOP_PAD + HEADER_HEIGHT / 2 + 4}" text-anchor="middle" '
            f'font-size="12" font-weight="600" fill="{ink_for_background(color)}">{label}</text>'
        )

    prev_timestamp = None
    for i, msg in enumerate(messages):
        row_y = TOP_PAD + HEADER_HEIGHT + ROW_HEIGHT * i + ROW_HEIGHT / 2
        sender_x = party_x.get(msg.sender, LEFT_MARGIN)
        target_x = party_x.get(msg.target, LEFT_MARGIN)
        if sender_x == target_x:
            target_x += 1  # defensive: keep the arrow visible if data is malformed

        timestamp_label = xml_escape(msg.log_timestamp.strftime("%H:%M:%S.%f")[:-3])
        svg.append(
            f'<text x="{LEFT_MARGIN - 14}" y="{row_y + 4}" text-anchor="end" font-size="11" '
            f'font-variant-numeric="tabular-nums" fill="{MUTED_INK}">{timestamp_label}</text>'
        )

        if prev_timestamp is not None:
            delta_ms = (msg.log_timestamp - prev_timestamp).total_seconds() * 1000
            severity = classify(delta_ms, settings)
            if severity != "good":
                badge = f"+{delta_ms:.0f}ms"
                badge_color = STATUS_COLOR[severity]
                badge_width = 14 + 6.2 * len(badge)
                badge_x = LEFT_MARGIN - 14 - badge_width
                svg.append(
                    f'<rect x="{badge_x}" y="{row_y - 25}" width="{badge_width}" height="16" '
                    f'rx="8" fill="{badge_color}" />'
                )
                svg.append(
                    f'<text x="{badge_x + badge_width / 2}" y="{row_y - 13}" text-anchor="middle" '
                    f'font-size="10" font-weight="600" fill="{ink_for_background(badge_color)}">{badge}</text>'
                )
        prev_timestamp = msg.log_timestamp

        svg.append(
            f'<line x1="{sender_x}" y1="{row_y}" x2="{target_x}" y2="{row_y}" '
            f'stroke="{SECONDARY_INK}" stroke-width="2" marker-end="url(#arrowhead)" />'
        )

        msg_type_label = xml_escape(settings.msgtype_name(msg.msg_type))
        mid_x = (sender_x + target_x) / 2
        svg.append(
            f'<text x="{mid_x}" y="{row_y - 20}" text-anchor="middle" font-size="12" '
            f'font-weight="600" fill="{SECONDARY_INK}">{msg_type_label}</text>'
        )
        detail = xml_escape(_summarize(msg, settings))
        if detail:
            svg.append(
                f'<text x="{mid_x}" y="{row_y - 7}" text-anchor="middle" font-size="10" '
                f'fill="{MUTED_INK}">{detail}</text>'
            )

    svg.append("</svg>")
    return "\n".join(svg)
