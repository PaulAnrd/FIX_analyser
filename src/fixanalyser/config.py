"""Load config.ini into a typed, immutable Settings object."""

from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    field_delimiter: str
    log_timestamp_format: str
    latency_warn_ms: float
    latency_critical_ms: float
    tags: dict[int, str]
    msgtype: dict[str, str]
    side: dict[str, str]
    ordstatus: dict[str, str]
    exectype: dict[str, str]
    parties: dict[str, str]

    def tag_name(self, tag: int) -> str:
        return self.tags.get(tag, str(tag))

    def msgtype_name(self, code: str | None) -> str:
        if code is None:
            return "?"
        return self.msgtype.get(code, code)

    def party_name(self, comp_id: str | None) -> str:
        if comp_id is None:
            return "?"
        return self.parties.get(comp_id, comp_id)

    def enum_name(self, section: str, code: str | None) -> str:
        if code is None:
            return "?"
        mapping = getattr(self, section)
        return mapping.get(code, code)


def load_config(path: str | Path) -> Settings:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"config file not found: {path}")

    parser = configparser.ConfigParser()
    parser.optionxform = str  # preserve case: CompIDs and MsgType codes are case-sensitive
    parser.read(path, encoding="utf-8")

    def section_str(name: str) -> dict[str, str]:
        return dict(parser.items(name)) if parser.has_section(name) else {}

    tags = {int(k): v for k, v in section_str("tags").items()}

    return Settings(
        field_delimiter=parser.get("general", "field_delimiter", fallback="|"),
        log_timestamp_format=parser.get(
            "general", "log_timestamp_format", fallback="%Y-%m-%dT%H:%M:%S.%f"
        ),
        latency_warn_ms=parser.getfloat("latency", "latency_warn_ms", fallback=150.0),
        latency_critical_ms=parser.getfloat("latency", "latency_critical_ms", fallback=400.0),
        tags=tags,
        msgtype=section_str("msgtype"),
        side=section_str("side"),
        ordstatus=section_str("ordstatus"),
        exectype=section_str("exectype"),
        parties=section_str("parties"),
    )
