"""Compute KPIs for one correlated FIX flow: counts, hop latencies and named
milestones (quote response time, order ack, fill), each flagged against the
warn/critical thresholds from config.ini.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fixanalyser.config import Settings
from fixanalyser.models import FixMessage
from fixanalyser.severity import classify as _severity


def compute_kpis(
    messages: list[FixMessage],
    correlation_id: str,
    settings: Settings,
    data_quality: dict | None = None,
) -> dict:
    generated_at = datetime.now(timezone.utc).isoformat()

    if not messages:
        result = {
            "quote_id": correlation_id,
            "generated_at": generated_at,
            "message_count": 0,
            "parties": [],
            "warnings": ["no messages found for this id"],
        }
        if data_quality is not None:
            result["data_quality"] = data_quality
        return result

    parties_seen: list[str] = []
    for msg in messages:
        for comp_id in (msg.sender, msg.target):
            name = settings.party_name(comp_id)
            if comp_id and name not in parties_seen:
                parties_seen.append(name)

    messages_by_party: dict[str, int] = {}
    messages_by_type: dict[str, int] = {}
    for msg in messages:
        party = settings.party_name(msg.sender)
        messages_by_party[party] = messages_by_party.get(party, 0) + 1
        msg_type = settings.msgtype_name(msg.msg_type)
        messages_by_type[msg_type] = messages_by_type.get(msg_type, 0) + 1

    start, end = messages[0].log_timestamp, messages[-1].log_timestamp
    warnings: list[str] = []
    if data_quality and data_quality.get("skipped"):
        warnings.append(
            f"{len(data_quality['skipped'])} matching line(s) could not be parsed and were "
            f"excluded -- see data_quality.skipped for detail"
        )
    hops = _compute_hop_latencies(messages, settings, warnings)
    milestones = _compute_milestones(messages, settings, warnings)

    result = {
        "quote_id": correlation_id,
        "generated_at": generated_at,
        "message_count": len(messages),
        "parties": parties_seen,
        "time_window": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "duration_ms": round((end - start).total_seconds() * 1000, 3),
        },
        "messages_by_party": messages_by_party,
        "messages_by_type": messages_by_type,
        "hop_latencies": hops,
        "milestones": milestones,
        "warnings": warnings,
    }
    if data_quality is not None:
        result["data_quality"] = data_quality
    return result


def _compute_hop_latencies(
    messages: list[FixMessage], settings: Settings, warnings: list[str]
) -> list[dict]:
    hops = []
    for i in range(1, len(messages)):
        prev, curr = messages[i - 1], messages[i]
        latency_ms = (curr.log_timestamp - prev.log_timestamp).total_seconds() * 1000
        severity = _severity(latency_ms, settings)
        hops.append(
            {
                "index": i,
                "from_msgtype": settings.msgtype_name(prev.msg_type),
                "to_msgtype": settings.msgtype_name(curr.msg_type),
                "from_party": settings.party_name(prev.sender),
                "to_party": settings.party_name(curr.sender),
                "timestamp": curr.log_timestamp.isoformat(),
                "latency_ms": round(latency_ms, 3),
                "severity": severity,
            }
        )
        if severity != "good":
            warnings.append(
                f"hop {i} ({hops[-1]['from_msgtype']} -> {hops[-1]['to_msgtype']}) "
                f"latency {latency_ms:.1f}ms is {severity}"
            )
    return hops


def _compute_milestones(
    messages: list[FixMessage], settings: Settings, warnings: list[str]
) -> dict:
    """Named, semantically-meaningful latencies on top of raw hop deltas.

    Detection is pattern-based on MsgType/ExecType so it degrades gracefully:
    a flow that isn't RFQ+order shaped simply yields fewer milestones, not an
    error.
    """
    milestones: dict[str, dict] = {}

    def record(key: str, label: str, latency_ms: float) -> None:
        severity = _severity(latency_ms, settings)
        milestones[key] = {
            "label": label,
            "latency_ms": round(latency_ms, 3),
            "severity": severity,
        }
        if severity != "good":
            warnings.append(f"{label}: {latency_ms:.1f}ms is {severity}")

    quote_requests = [m for m in messages if m.msg_type == "R"]
    quotes = [m for m in messages if m.msg_type == "S"]
    for req in quote_requests:
        venue = req.target
        response = next(
            (q for q in quotes if q.sender == venue and q.log_timestamp > req.log_timestamp),
            None,
        )
        if response is None:
            continue
        latency_ms = (response.log_timestamp - req.log_timestamp).total_seconds() * 1000
        record(
            f"quote_response_{venue}",
            f"{settings.party_name(venue)} quote response time",
            latency_ms,
        )

    orders = [m for m in messages if m.msg_type == "D"]
    for order in orders:
        venue = order.target
        ack = next(
            (
                m
                for m in messages
                if m.msg_type == "8"
                and m.sender == venue
                and m.get(150) == "0"
                and m.log_timestamp > order.log_timestamp
            ),
            None,
        )
        if ack is None:
            continue
        ack_latency_ms = (ack.log_timestamp - order.log_timestamp).total_seconds() * 1000
        record(
            f"order_ack_{venue}", f"Order ack latency ({settings.party_name(venue)})", ack_latency_ms
        )

        fill = next(
            (
                m
                for m in messages
                if m.msg_type == "8"
                and m.sender == venue
                and m.get(150) == "F"
                and m.log_timestamp > ack.log_timestamp
            ),
            None,
        )
        if fill is not None:
            fill_latency_ms = (fill.log_timestamp - ack.log_timestamp).total_seconds() * 1000
            record(
                f"ack_to_fill_{venue}",
                f"Ack to fill latency ({settings.party_name(venue)})",
                fill_latency_ms,
            )

    return milestones


def write_kpis(kpis: dict, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "w", encoding="utf-8") as fh:
        json.dump(kpis, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
