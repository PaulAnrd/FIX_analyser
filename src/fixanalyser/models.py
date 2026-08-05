"""Data model for a single parsed FIX message."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True)
class FixMessage:
    """One FIX message as recovered from a log line.

    ``log_timestamp`` is the local capture time the logging engine wrote
    *before* the FIX body -- it is what lets independent log files (client,
    per-venue) be merged into a single, correctly ordered flow. ``tags`` keeps
    insertion order, matching the wire order of the original message.
    """

    log_timestamp: datetime
    direction: str
    source_file: str
    line_no: int
    tags: dict[int, str] = field(default_factory=dict)

    def get(self, tag: int, default: str | None = None) -> str | None:
        return self.tags.get(tag, default)

    @property
    def msg_type(self) -> str | None:
        return self.tags.get(35)

    @property
    def sender(self) -> str | None:
        return self.tags.get(49)

    @property
    def target(self) -> str | None:
        return self.tags.get(56)


def parse_fix_body(body: str) -> dict[int, str]:
    """Split a raw ``tag=value`` FIX body into an ordered ``{tag: value}`` dict.

    Accepts SOH (0x01), pipe or caret as the field separator -- whichever the
    log line actually uses -- since logging engines commonly substitute SOH
    with a printable character for readability.
    """
    body = body.strip()
    for delimiter in ("\x01", "|", "^"):
        if delimiter in body:
            fields = body.split(delimiter)
            break
    else:
        fields = body.split()

    tags: dict[int, str] = {}
    for entry in fields:
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        raw_tag, _, value = entry.partition("=")
        raw_tag = raw_tag.strip()
        if not raw_tag.isdigit():
            continue
        tags[int(raw_tag)] = value.strip()
    return tags
