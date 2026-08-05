"""Assemble the self-contained HTML report: sequence diagram first, then the
KPI summary, charts and detail tables. No external CSS/JS/fonts -- this has
to open on an air-gapped desk.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from fixanalyser import __version__
from fixanalyser.config import Settings
from fixanalyser.models import FixMessage
from fixanalyser.sequence_diagram import build_sequence_diagram_svg

_CSS = """
:root {
  --surface:#fcfcfb; --page:#f9f9f7; --ink:#0b0b0b; --ink-2:#52514e; --muted:#898781;
  --gridline:#e1e0d9; --baseline:#c3c2b7; --border:rgba(11,11,11,0.10);
  --good:#0ca30c; --warning:#fab219; --critical:#d03b3b;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--page); color: var(--ink);
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px; line-height: 1.5;
}
.wrap { max-width: 1120px; margin: 0 auto; padding: 32px 24px 64px; }
header.report-header { margin-bottom: 28px; }
header.report-header h1 { font-size: 22px; margin: 0 0 4px; }
header.report-header .subtitle { color: var(--ink-2); font-size: 13px; }
header.report-header .subtitle code {
  background: var(--surface); border: 1px solid var(--border); border-radius: 4px;
  padding: 1px 6px; font-size: 12px;
}
section { margin-bottom: 32px; }
h2 {
  font-size: 13px; text-transform: uppercase; letter-spacing: .04em;
  color: var(--ink-2); margin: 0 0 12px; font-weight: 600;
}
.card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 20px;
}
.scroll-x { overflow-x: auto; }
.kpi-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
.stat-tile {
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 14px 16px;
}
.stat-tile .label { color: var(--ink-2); font-size: 12px; margin-bottom: 6px; }
.stat-tile .value { font-size: 26px; font-weight: 600; }
.stat-tile .value.status-good { color: var(--good); }
.stat-tile .value.status-warning { color: #9a6b00; }
.stat-tile .value.status-critical { color: var(--critical); }
.charts-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }
.charts-row img { max-width: 100%; height: auto; display: block; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td {
  text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--gridline);
  font-variant-numeric: tabular-nums;
}
th { color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; letter-spacing: .03em; }
tr:last-child td { border-bottom: none; }
.badge {
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px;
  font-weight: 600; color: #fff;
}
.badge-good { background: var(--good); }
.badge-warning { background: var(--warning); color: #4a3400; }
.badge-critical { background: var(--critical); }
ul.warnings { margin: 0; padding: 0; list-style: none; }
ul.warnings li {
  padding: 8px 12px; margin-bottom: 6px; border-left: 3px solid var(--baseline);
  background: var(--surface); border-radius: 0 6px 6px 0; font-size: 13px;
}
ul.warnings li.critical { border-left-color: var(--critical); }
ul.warnings li.warning { border-left-color: var(--warning); }
footer { color: var(--muted); font-size: 12px; margin-top: 40px; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }
@media (max-width: 720px) { .two-col { grid-template-columns: 1fr; } }
"""


def _badge(severity: str) -> str:
    return f'<span class="badge badge-{severity}">{severity.title()}</span>'


def _fmt_ms(value: float) -> str:
    return f"{value:,.1f} ms" if value < 1000 else f"{value / 1000:,.2f} s"


def _worst_severity(kpis: dict) -> str:
    severities = [h["severity"] for h in kpis.get("hop_latencies", [])]
    severities += [m["severity"] for m in kpis.get("milestones", {}).values()]
    if "critical" in severities:
        return "critical"
    if "warning" in severities:
        return "warning"
    return "good"


def _stat_tiles(kpis: dict) -> str:
    duration = kpis.get("time_window", {}).get("duration_ms")
    worst = _worst_severity(kpis)
    warnings_count = len(kpis.get("warnings", []))
    tiles = [
        ("Messages", str(kpis.get("message_count", 0)), "good"),
        ("Parties", str(len(kpis.get("parties", []))), "good"),
        ("Flow duration", _fmt_ms(duration) if duration is not None else "n/a", "good"),
        (
            "Warnings",
            str(warnings_count),
            worst if warnings_count else "good",
        ),
    ]
    cells = "".join(
        f'<div class="stat-tile"><div class="label">{xml_escape(label)}</div>'
        f'<div class="value status-{status}">{xml_escape(value)}</div></div>'
        for label, value, status in tiles
    )
    return f'<div class="kpi-row">{cells}</div>'


def _messages_by_table(counts: dict, header: str) -> str:
    rows = "".join(
        f"<tr><td>{xml_escape(name)}</td><td>{count}</td></tr>"
        for name, count in sorted(counts.items(), key=lambda kv: -kv[1])
    )
    return (
        f"<table><thead><tr><th>{xml_escape(header)}</th><th>Messages</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _milestones_table(milestones: dict) -> str:
    if not milestones:
        return "<p style='color:var(--muted); font-size:13px;'>No named milestones detected for this flow.</p>"
    rows = "".join(
        f"<tr><td>{xml_escape(m['label'])}</td><td>{_fmt_ms(m['latency_ms'])}</td>"
        f"<td>{_badge(m['severity'])}</td></tr>"
        for m in milestones.values()
    )
    return (
        "<table><thead><tr><th>Milestone</th><th>Latency</th><th>Status</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _hop_table(hops: list[dict]) -> str:
    if not hops:
        return "<p style='color:var(--muted); font-size:13px;'>Only one message in this flow -- no hops to compare.</p>"
    rows = "".join(
        f"<tr><td>{h['index']}</td><td>{xml_escape(h['from_msgtype'])} &rarr; {xml_escape(h['to_msgtype'])}</td>"
        f"<td>{xml_escape(h['timestamp'])}</td><td>{_fmt_ms(h['latency_ms'])}</td>"
        f"<td>{_badge(h['severity'])}</td></tr>"
        for h in hops
    )
    return (
        "<table><thead><tr><th>#</th><th>Transition</th><th>Timestamp</th>"
        f"<th>Latency</th><th>Status</th></tr></thead><tbody>{rows}</tbody></table>"
    )


def _data_quality_block(dq: dict | None) -> str:
    if dq is None:
        return ""
    rows = [
        ("Lines matched (grep-equivalent count)", dq.get("lines_matched", "n/a")),
        ("Raw captures parsed", dq.get("raw_captures", "n/a")),
        ("Logical messages (after collapsing duplicate captures)", dq.get("logical_messages", "n/a")),
        ("Duplicate captures collapsed", dq.get("duplicate_captures_collapsed", "n/a")),
        ("Lines skipped (parse failure)", len(dq.get("skipped") or [])),
    ]
    table_rows = "".join(
        f"<tr><td>{xml_escape(str(label))}</td><td>{xml_escape(str(value))}</td></tr>"
        for label, value in rows
    )
    table = f"<table><tbody>{table_rows}</tbody></table>"

    skipped = dq.get("skipped") or []
    if skipped:
        items = "".join(f'<li class="critical">{xml_escape(s)}</li>' for s in skipped)
        detail = (
            '<p style="margin-top:12px; color:var(--ink-2); font-size:13px;">'
            "These lines matched the id but could not be parsed, and are excluded from "
            f"everything below:</p><ul class=\"warnings\">{items}</ul>"
        )
    else:
        detail = (
            '<p style="margin-top:12px; color:var(--ink-2); font-size:13px;">'
            "Every line that matched the id was successfully parsed -- nothing was "
            "silently dropped.</p>"
        )
    return f'<section><h2>Data Quality</h2><div class="card">{table}{detail}</div></section>'


def _warnings_list(warnings: list[str]) -> str:
    if not warnings:
        return "<p style='color:var(--ink-2); font-size:13px;'>No threshold breaches detected.</p>"
    items = []
    for w in warnings:
        css_class = "critical" if "critical" in w else ("warning" if "warning" in w else "")
        items.append(f'<li class="{css_class}">{xml_escape(w)}</li>')
    return f'<ul class="warnings">{"".join(items)}</ul>'


def render_html_report(
    kpis: dict,
    messages: list[FixMessage],
    settings: Settings,
    chart_files: dict[str, bool],
    source_files: list[str],
) -> str:
    quote_id = xml_escape(kpis.get("quote_id", ""))
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    diagram_svg = build_sequence_diagram_svg(messages, settings)

    chart_markup = "".join(
        f'<div><img src="img/{name}" alt="{name}" /></div>'
        for name, rendered in chart_files.items()
        if rendered
    )
    if not chart_markup:
        chart_markup = "<p style='color:var(--muted); font-size:13px;'>Not enough data points to chart.</p>"

    sources = ", ".join(xml_escape(s) for s in source_files) or "n/a"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>FIX Flow Report -- {quote_id}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="report-header">
    <h1>FIX Flow Analysis</h1>
    <div class="subtitle">
      Correlation id <code>{quote_id}</code> &middot; generated {generated_at} &middot;
      sources: {sources}
    </div>
  </header>

  <section>
    {_stat_tiles(kpis)}
  </section>

  {_data_quality_block(kpis.get("data_quality"))}

  <section>
    <h2>Message Sequence</h2>
    <div class="card scroll-x">
      {diagram_svg}
    </div>
  </section>

  <section>
    <h2>Latency</h2>
    <div class="charts-row">{chart_markup}</div>
  </section>

  <section>
    <h2>Milestones</h2>
    <div class="card">{_milestones_table(kpis.get("milestones", {}))}</div>
  </section>

  <section>
    <h2>Hop-by-hop Latency</h2>
    <div class="card scroll-x">{_hop_table(kpis.get("hop_latencies", []))}</div>
  </section>

  <section>
    <div class="two-col">
      <div>
        <h2>Messages by Party</h2>
        <div class="card">{_messages_by_table(kpis.get("messages_by_party", {}), "Party")}</div>
      </div>
      <div>
        <h2>Messages by Type</h2>
        <div class="card">{_messages_by_table(kpis.get("messages_by_type", {}), "Message Type")}</div>
      </div>
    </div>
  </section>

  <section>
    <h2>Warnings</h2>
    {_warnings_list(kpis.get("warnings", []))}
  </section>

  <footer>
    Generated by fixanalyser v{__version__} &middot; KPIs: <code>kpis.json</code> &middot;
    thresholds: warn &ge; {settings.latency_warn_ms:.0f}ms, critical &ge; {settings.latency_critical_ms:.0f}ms
  </footer>
</div>
</body>
</html>
"""


def write_report(html: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
