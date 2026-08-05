#!/usr/bin/env python3
"""fixanalyser CLI.

    python src/main.py generate-sample
    python src/main.py analyze --id QR2026080500511
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fixanalyser import charts, kpi, report, sample_data  # noqa: E402
from fixanalyser.config import load_config  # noqa: E402
from fixanalyser.extract import deduplicate_by_message, extract_messages, write_merged_log  # noqa: E402

logger = logging.getLogger("fixanalyser")

ROOT_DIR = SRC_DIR.parent
DEFAULT_CONFIG = ROOT_DIR / "config" / "config.ini"
DEFAULT_DATA_DIR = ROOT_DIR / "data"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "output"


def _discover_logs(data_dir: Path) -> list[Path]:
    return sorted(list(data_dir.glob("*.log")) + list(data_dir.glob("*.log.gz")))


def cmd_generate_sample(args: argparse.Namespace) -> int:
    written = sample_data.generate_sample_logs(args.data_dir, venue=args.venue, seed=args.seed)
    for path in written.values():
        logger.info("wrote %s", path)
    print(f"Sample logs written to {args.data_dir}/ (venue={args.venue})")
    print(f"Try: python src/main.py analyze --id {sample_data.DEFAULT_QUOTE_ID}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    settings = load_config(args.config)

    log_files = args.logs or _discover_logs(args.data_dir)
    if not log_files:
        logger.error("no log files found in %s (and none passed via --logs)", args.data_dir)
        return 1

    logger.info("searching %d file(s) for %r", len(log_files), args.id)
    extraction = extract_messages(log_files, args.id, settings, tag=args.tag)
    if extraction.skipped:
        logger.warning("%d matching line(s) could not be parsed:", len(extraction.skipped))
        for line in extraction.skipped:
            logger.warning("  %s", line)

    if not extraction.messages:
        logger.error("no messages found for id %r", args.id)
        return 1
    logger.info(
        "found %d messages (%d lines matched %r), spanning %s to %s",
        len(extraction.messages),
        extraction.lines_matched,
        args.id,
        extraction.messages[0].log_timestamp,
        extraction.messages[-1].log_timestamp,
    )

    merged_path = args.data_dir / f"{args.id}.jsonl"
    write_merged_log(extraction.messages, merged_path)
    logger.info(
        "merged, time-sorted audit trail (%d raw lines) written to %s",
        len(extraction.messages),
        merged_path,
    )

    flow = deduplicate_by_message(extraction.messages)
    logger.info("%d logical messages after collapsing duplicate captures", len(flow))

    data_quality = {
        "source_files": [str(p) for p in log_files],
        "audit_trail": str(merged_path),
        "lines_matched": extraction.lines_matched,
        "raw_captures": len(extraction.messages),
        "logical_messages": len(flow),
        "duplicate_captures_collapsed": len(extraction.messages) - len(flow),
        "skipped": extraction.skipped,
    }

    # Everything for this id lives under its own directory -- analyzing a
    # different id never overwrites a previous run's report or charts.
    run_dir = args.output_dir / args.id

    kpis = kpi.compute_kpis(flow, args.id, settings, data_quality=data_quality)
    kpi_path = run_dir / "kpis.json"
    kpi.write_kpis(kpis, kpi_path)
    logger.info("KPIs written to %s", kpi_path)

    img_dir = run_dir / "img"
    chart_files = {
        "hop_latency.png": charts.render_hop_latency_chart(kpis, img_dir / "hop_latency.png"),
        "messages_by_party.png": charts.render_messages_by_party_chart(
            kpis, img_dir / "messages_by_party.png"
        ),
    }

    html = report.render_html_report(
        kpis, flow, settings, chart_files, [p.name for p in log_files]
    )
    report_path = run_dir / "report.html"
    report.write_report(html, report_path)
    logger.info("report written to %s", report_path)

    print(
        f"Analyzed {len(flow)} messages ({len(extraction.messages)} raw log lines, "
        f"{len(extraction.skipped)} skipped) for {args.id}"
    )
    print(f"  KPIs:   {kpi_path}")
    print(f"  Report: {report_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fixanalyser", description="Extract, correlate and report on FIX message flows."
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="only log warnings and errors")
    subparsers = parser.add_subparsers(dest="command", required=True)

    sample = subparsers.add_parser(
        "generate-sample", help="write a fake gateway (client-leg + market-leg) log set for one venue"
    )
    sample.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="where to write the fake logs (default: data/ -- the same place you'd cp real, "
        "already-grepped logs into before running analyze)",
    )
    sample.add_argument(
        "--venue",
        default=sample_data.DEFAULT_VENUE,
        help="venue CompID to simulate, e.g. TWB or BGG (investigate one venue per run)",
    )
    sample.add_argument("--seed", type=int, default=42)
    sample.set_defaults(func=cmd_generate_sample)

    analyze = subparsers.add_parser(
        "analyze", help="extract, sort, compute KPIs and render the report for one id"
    )
    analyze.add_argument("--id", required=True, help="correlation id to grep for (e.g. QuoteReqID)")
    analyze.add_argument(
        "--tag",
        type=int,
        default=None,
        help="restrict the match to this FIX tag (default: substring match anywhere on the line, like grep)",
    )
    analyze.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    analyze.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="directory to search for *.log/*.log.gz when --logs isn't given, and where the "
        "merged audit trail (<id>.jsonl) is written (default: data/)",
    )
    analyze.add_argument(
        "--logs", type=Path, nargs="*", default=None, help="explicit log files (overrides --data-dir)"
    )
    analyze.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="parent directory for this id's report -- actual output goes to <output-dir>/<id>/",
    )
    analyze.set_defaults(func=cmd_analyze)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
