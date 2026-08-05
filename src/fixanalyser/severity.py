"""Single definition of the good/warning/critical latency bands, shared by
KPI computation, the sequence diagram and the charts so all three agree."""

from __future__ import annotations

from fixanalyser.config import Settings


def classify(latency_ms: float, settings: Settings) -> str:
    if latency_ms >= settings.latency_critical_ms:
        return "critical"
    if latency_ms >= settings.latency_warn_ms:
        return "warning"
    return "good"
