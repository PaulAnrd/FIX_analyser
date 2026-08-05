"""Matplotlib charts for the report -- default matplotlib style throughout,
no custom rcParams. The only colour choice made here is severity on the hop
latency chart (good/warning/critical), since that's the data, not decoration;
everything else is left to matplotlib's own defaults. Headless (Agg) backend
-- this runs on servers with no display.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

from pathlib import Path  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

STATUS_COLOR = {"good": "tab:green", "warning": "tab:orange", "critical": "tab:red"}

# Both charts render at this exact size regardless of how much data they
# hold, so the two PNGs always line up edge to edge in the report's grid --
# matplotlib bakes pixel dimensions into the image itself, so this has to be
# fixed here rather than left to CSS.
FIGSIZE = (9.0, 4.0)

_ABBREVIATIONS = {
    "QuoteRequest": "QuoteReq",
    "QuoteRequestReject": "QuoteReqRej",
    "ExecutionReport": "ExecReport",
    "NewOrderSingle": "NewOrder",
    "OrderCancelRequest": "CancelReq",
    "OrderCancelReplaceRequest": "CancelReplace",
}


def _abbreviate(msg_type_name: str) -> str:
    return _ABBREVIATIONS.get(msg_type_name, msg_type_name)


def render_hop_latency_chart(kpis: dict, destination: Path) -> bool:
    """One bar per message-to-message hop, coloured by severity. Returns False
    (and writes nothing) when there are fewer than two messages to compare."""
    hops = kpis.get("hop_latencies") or []
    if not hops:
        return False

    fig, ax = plt.subplots(figsize=FIGSIZE)

    x = range(1, len(hops) + 1)
    values = [h["latency_ms"] for h in hops]
    colors = [STATUS_COLOR[h["severity"]] for h in hops]
    bars = ax.bar(x, values, color=colors)

    for bar, hop in zip(bars, hops):
        if hop["severity"] != "good":
            ax.annotate(
                f"{hop['latency_ms']:.0f}",
                (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                fontsize=8,
            )

    ax.set_xticks(list(x))
    ax.set_xticklabels(
        [f"{_abbreviate(h['from_msgtype'])}\n{_abbreviate(h['to_msgtype'])}" for h in hops],
        fontsize=7,
    )
    ax.set_ylabel("Latency between consecutive messages (ms)")

    handles = [plt.Rectangle((0, 0), 1, 1, color=color) for color in STATUS_COLOR.values()]
    ax.legend(handles, [s.capitalize() for s in STATUS_COLOR], loc="upper left", bbox_to_anchor=(1.01, 1.0))

    fig.tight_layout()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination)
    plt.close(fig)
    return True


def render_messages_by_party_chart(kpis: dict, destination: Path) -> bool:
    """One bar per counterparty, message counts sent by that party."""
    counts = kpis.get("messages_by_party") or {}
    if not counts:
        return False

    parties = kpis.get("parties") or list(counts.keys())
    parties = [p for p in parties if p in counts]
    values = [counts[p] for p in parties]

    fig, ax = plt.subplots(figsize=FIGSIZE)

    bars = ax.bar(parties, values)
    for bar, value in zip(bars, values):
        ax.annotate(
            str(value),
            (bar.get_x() + bar.get_width() / 2, bar.get_height()),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            fontsize=9,
        )
    ax.set_ylabel("Messages sent")
    max_val = max(values)
    ax.set_ylim(0, max_val * 1.2 if max_val else 1)

    fig.tight_layout()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination)
    plt.close(fig)
    return True
