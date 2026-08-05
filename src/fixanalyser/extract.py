"""Grep-equivalent extraction of a single flow's messages from raw log files.

Each log file is written independently and is only chronological *within
itself*. Grepping several such files for one correlation id yields matches in
file order, not wall-clock order -- callers must merge-sort on the parsed
timestamp before the result means anything.

A given wire message may show up in more than one source: e.g. a market
access team observing the leg between a gateway and a venue may have both the
gateway's own session log and an independent market-data dump/tap recording
the same traffic. ``deduplicate_by_message`` collapses however many times
(one or several) a message was captured into a single logical entry.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fixanalyser.config import Settings
from fixanalyser.models import FixMessage, parse_fix_body

logger = logging.getLogger(__name__)

_LOG_LINE_RE = re.compile(r"^(?P<ts>\S+)\s+(?P<direction>[A-Z]+)\s+(?P<body>.*)$")


@dataclass(frozen=True)
class ExtractionResult:
    """Every matching line, plus an honest account of what could not be used.

    ``lines_matched`` is every line that contained the correlation id, before
    any parsing was attempted -- the same count ``grep -c`` would report. Some
    of those may be deliberately excluded afterwards (``--tag`` restricts to a
    specific FIX tag, so a substring hit elsewhere on the line is correctly
    dropped); the rest either become a message or, if parsing failed, an entry
    in ``skipped``. A parse failure is always recorded here, not just logged
    to the console -- nothing that matched is ever dropped without a trace.
    """

    messages: list[FixMessage]
    lines_matched: int
    skipped: list[str] = field(default_factory=list)


def _open_text(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "rt", encoding="utf-8", errors="replace")


def _iter_lines(path: Path):
    with _open_text(path) as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            yield line_no, raw_line.rstrip("\n")


def extract_messages(
    log_files: list[Path],
    correlation_id: str,
    settings: Settings,
    tag: int | None = None,
) -> ExtractionResult:
    """Search ``log_files`` for ``correlation_id`` and return the flow, time-sorted.

    Mirrors ``grep <correlation_id> file1 file2 ...``: any line containing the
    id as a substring is a candidate (counted in ``lines_matched``, the same
    number ``grep -c`` would report). If ``tag`` is given, a candidate is only
    turned into a message when that specific FIX tag carries the id (tighter,
    avoids accidental substring collisions with unrelated fields) -- that is a
    deliberate, expected exclusion, not a data-quality problem, so it is not
    added to ``skipped``. Every file is read start to end -- there is no early
    exit, so a match late in a large file is never missed.
    """
    messages: list[FixMessage] = []
    skipped: list[str] = []
    lines_matched = 0

    for path in log_files:
        if not path.is_file():
            logger.warning("log file not found, skipping: %s", path)
            skipped.append(f"{path}: file not found")
            continue

        for line_no, line in _iter_lines(path):
            if correlation_id not in line:
                continue
            lines_matched += 1

            match = _LOG_LINE_RE.match(line)
            if not match:
                logger.warning("unparseable line %s:%d, skipping", path.name, line_no)
                skipped.append(f"{path.name}:{line_no}: line did not match the expected log format")
                continue

            try:
                log_timestamp = datetime.strptime(match["ts"], settings.log_timestamp_format)
            except ValueError:
                logger.warning(
                    "bad timestamp %r at %s:%d, skipping", match["ts"], path.name, line_no
                )
                skipped.append(
                    f"{path.name}:{line_no}: timestamp {match['ts']!r} did not match "
                    f"log_timestamp_format in config.ini"
                )
                continue

            tags = parse_fix_body(match["body"])
            if tag is not None and tags.get(tag) != correlation_id:
                continue  # substring hit elsewhere on the line -- correctly excluded, not a skip

            messages.append(
                FixMessage(
                    log_timestamp=log_timestamp,
                    direction=match["direction"],
                    source_file=path.name,
                    line_no=line_no,
                    tags=tags,
                )
            )

    messages.sort(key=lambda m: (m.log_timestamp, m.source_file, m.line_no))
    return ExtractionResult(messages=messages, lines_matched=lines_matched, skipped=skipped)


def deduplicate_by_message(messages: list[FixMessage]) -> list[FixMessage]:
    """Collapse however many times one wire message was captured -- once (a
    single log covered that leg) or several (e.g. a gateway's own session log
    plus an independent market-data dump of the same leg) -- into a single
    logical message.

    Identity is (SenderCompID, TargetCompID, MsgSeqNum, MsgType) -- the same
    triple a real FIX session uses, and MsgSeqNum(34) is a required header
    field on every FIX message, so this is safe in practice. If a message is
    ever missing it regardless (a non-conformant log), it is never merged with
    anything -- kept as its own entry -- so the failure mode is a harmless
    duplicate in the report, never a silently dropped message.

    A ``SEND`` record wins when one is present, since that is the message's
    true origination time (its own local clock, not a downstream observer's);
    otherwise whichever capture sorts first is kept. This view is for analysis
    (KPIs, charts, sequence diagram); ``write_merged_log`` keeps every raw
    line for audit purposes.
    """
    best: dict[tuple, FixMessage] = {}
    for i, msg in enumerate(messages):
        seq = msg.get(34)
        key = (msg.sender, msg.target, seq, msg.msg_type) if seq is not None else (id(msg), i)
        current = best.get(key)
        if current is None or (msg.direction == "SEND" and current.direction != "SEND"):
            best[key] = msg
    deduped = list(best.values())
    deduped.sort(key=lambda m: (m.log_timestamp, m.source_file, m.line_no))
    return deduped


def write_merged_log(messages: list[FixMessage], destination: Path) -> None:
    """Persist the time-sorted flow as JSON Lines -- an audit trail of what was
    extracted and in what order, independent of any later analysis choices."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "w", encoding="utf-8") as fh:
        for msg in messages:
            record = {
                "log_timestamp": msg.log_timestamp.isoformat(),
                "direction": msg.direction,
                "source_file": msg.source_file,
                "line_no": msg.line_no,
                "tags": {str(tag): value for tag, value in msg.tags.items()},
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
