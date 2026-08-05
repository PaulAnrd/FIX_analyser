"""Generate an illustrative fake log set for a market-access gateway (RTMA)
sitting between the trading tool and one venue at a time. Two RTMA-owned
session logs -- one per leg -- plus an independent market-data dump that
redundantly re-captures the market-facing leg, illustrating that a given
wire message may be seen once (client leg: only RTMA's own log covers it) or
twice (market leg: RTMA's own log and a separate dump/tap both do).

Not a byte-accurate FIX dump -- BodyLength(9) and CheckSum(10) are
placeholders. Good enough to exercise extraction, time-sorting, KPI
computation and reporting end to end without a real trading system on hand.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"
FIELD_DELIMITER = "|"

TRADING_TOOL = "TRADING_TOOL"
RTMA = "RTMA"
DEFAULT_VENUE = "TWB"
DEFAULT_QUOTE_ID = "QR2026080500511"


@dataclass
class _Event:
    offset_ms: float
    sender: str
    target: str
    tags: dict[int, str]  # must include 35 (MsgType); order here becomes wire order
    market_leg: bool  # RTMA<->venue (also captured by the market dump) vs RTMA<->trading tool


def _events(venue: str) -> list[_Event]:
    qr = DEFAULT_QUOTE_ID
    quote_id = f"{venue}-Q-1"
    order_id = "TT-ORD-4471"
    exec_id_new = f"{venue}-EXEC-1"
    exec_id_fill = f"{venue}-EXEC-2"
    venue_order_id = f"{venue}-ORD-8821"

    quote_fields = {55: "EUR/USD", 54: "1", 38: "5000000"}
    flow = [
        _Event(0, TRADING_TOOL, RTMA, {35: "R", 131: qr, **quote_fields}, False),
        _Event(3, RTMA, venue, {35: "R", 131: qr, **quote_fields}, True),
        _Event(
            95, venue, RTMA,
            {35: "S", 117: quote_id, 131: qr, **quote_fields, 44: "1.08420"},
            True,
        ),
        _Event(
            98, RTMA, TRADING_TOOL,
            {35: "S", 117: quote_id, 131: qr, **quote_fields, 44: "1.08420"},
            False,
        ),
        _Event(
            260, TRADING_TOOL, RTMA,
            {35: "D", 11: order_id, 117: quote_id, 131: qr, **quote_fields, 40: "2", 44: "1.08420"},
            False,
        ),
        _Event(
            263, RTMA, venue,
            {35: "D", 11: order_id, 117: quote_id, 131: qr, **quote_fields, 40: "2", 44: "1.08420"},
            True,
        ),
        _Event(
            283, venue, RTMA,
            {
                35: "8", 37: venue_order_id, 11: order_id, 17: exec_id_new, 150: "0", 39: "0",
                131: qr, **quote_fields, 14: "0", 151: "5000000",
            },
            True,
        ),
        _Event(
            286, RTMA, TRADING_TOOL,
            {
                35: "8", 37: venue_order_id, 11: order_id, 17: exec_id_new, 150: "0", 39: "0",
                131: qr, **quote_fields, 14: "0", 151: "5000000",
            },
            False,
        ),
        _Event(
            720, venue, RTMA,
            {
                35: "8", 37: venue_order_id, 11: order_id, 17: exec_id_fill, 150: "F", 39: "2",
                131: qr, **quote_fields, 14: "5000000", 151: "0", 6: "1.08420",
            },
            True,
        ),
        _Event(
            723, RTMA, TRADING_TOOL,
            {
                35: "8", 37: venue_order_id, 11: order_id, 17: exec_id_fill, 150: "F", 39: "2",
                131: qr, **quote_fields, 14: "5000000", 151: "0", 6: "1.08420",
            },
            False,
        ),
    ]

    qr2 = "QR2026080500512"
    noise_fields = {55: "GBP/USD", 54: "2", 38: "2000000"}
    noise = [
        _Event(20, TRADING_TOOL, RTMA, {35: "R", 131: qr2, **noise_fields}, False),
        _Event(24, RTMA, venue, {35: "R", 131: qr2, **noise_fields}, True),
        _Event(60, venue, RTMA, {35: "AG", 131: qr2, 58: "Market closed for GBP/USD"}, True),
        _Event(64, RTMA, TRADING_TOOL, {35: "AG", 131: qr2, 58: "Market closed for GBP/USD"}, False),
    ]

    return sorted(flow + noise, key=lambda e: e.offset_ms)


def _format_line(ts: datetime, direction: str, tags: dict[int, str]) -> str:
    body = FIELD_DELIMITER.join(f"{tag}={value}" for tag, value in tags.items())
    return f"{ts.strftime(TIMESTAMP_FORMAT)[:-3]} {direction} {body}"


def generate_sample_logs(
    output_dir: Path, venue: str = DEFAULT_VENUE, seed: int = 42
) -> dict[str, Path]:
    """Write client_leg.log, market_leg.log and market_dump.log into output_dir,
    each internally time-sorted -- exactly like real independent log sources.

    Investigate one venue at a time: re-run with a different ``venue`` to look
    at another one (e.g. "BGG" instead of the default "TWB").
    """
    rng = random.Random(seed)
    t0 = datetime(2026, 8, 5, 9, 30, 0)

    seq_by_sender: dict[str, int] = {}
    client_leg: list[str] = []
    market_leg: list[str] = []
    market_dump: list[str] = []

    for event in _events(venue):
        seq_by_sender[event.sender] = seq_by_sender.get(event.sender, 0) + 1
        send_ts = t0 + timedelta(milliseconds=event.offset_ms)

        body_tags: dict[int, str] = {
            8: "FIX.4.4",
            9: "000",
            35: event.tags[35],
            34: str(seq_by_sender[event.sender]),
            49: event.sender,
            56: event.target,
            52: send_ts.strftime("%Y%m%d-%H:%M:%S.%f")[:-3],
        }
        body_tags.update({tag: value for tag, value in event.tags.items() if tag != 35})
        body_tags[10] = "000"

        # RTMA's own logs record accurate SEND/RECV from its own vantage point.
        direction = "SEND" if event.sender == RTMA else "RECV"
        line = _format_line(send_ts, direction, body_tags)

        if event.market_leg:
            market_leg.append(line)
            # An independent wire tap/market-data dump has its own capture
            # clock -- same message, a slightly different observed timestamp.
            tap_ts = send_ts + timedelta(milliseconds=rng.uniform(0.5, 3.5))
            market_dump.append(_format_line(tap_ts, "TAP", body_tags))
        else:
            client_leg.append(line)

    output_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "client_leg.log": client_leg,
        "market_leg.log": market_leg,
        "market_dump.log": market_dump,
    }
    written: dict[str, Path] = {}
    for filename, lines in files.items():
        lines.sort()  # ISO-8601 prefix -> lexicographic sort is chronological
        path = output_dir / filename
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written[filename] = path
    return written
