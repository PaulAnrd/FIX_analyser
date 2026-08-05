"""Unit tests for fixanalyser. Run with:

    .venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fixanalyser.config import load_config  # noqa: E402
from fixanalyser.extract import deduplicate_by_message, extract_messages  # noqa: E402
from fixanalyser.kpi import compute_kpis  # noqa: E402
from fixanalyser.models import FixMessage, parse_fix_body  # noqa: E402
from fixanalyser.report import render_html_report  # noqa: E402
from fixanalyser.sample_data import DEFAULT_QUOTE_ID, generate_sample_logs  # noqa: E402
from fixanalyser.sequence_diagram import build_sequence_diagram_svg  # noqa: E402
from fixanalyser.severity import classify  # noqa: E402

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "config.ini"


class ParseFixBodyTests(unittest.TestCase):
    def test_pipe_delimiter(self):
        tags = parse_fix_body("35=D|49=CLIENT|56=IG|38=100")
        self.assertEqual(tags, {35: "D", 49: "CLIENT", 56: "IG", 38: "100"})

    def test_soh_delimiter(self):
        tags = parse_fix_body("35=D\x0149=CLIENT\x0156=IG\x01")
        self.assertEqual(tags, {35: "D", 49: "CLIENT", 56: "IG"})

    def test_ignores_malformed_entries(self):
        tags = parse_fix_body("35=D|garbage|=novalue|56=IG")
        self.assertEqual(tags, {35: "D", 56: "IG"})

    def test_preserves_wire_order(self):
        tags = parse_fix_body("8=FIX.4.4|9=100|35=D|10=000")
        self.assertEqual(list(tags.keys()), [8, 9, 35, 10])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_config(CONFIG_PATH)

    def test_case_sensitive_party_lookup(self):
        # ConfigParser lowercases keys by default -- must be overridden, or a
        # mixed-case CompID like "RTMA" would silently fail to resolve.
        self.assertEqual(self.settings.party_name("RTMA"), "RTMA")
        self.assertEqual(self.settings.party_name("TRADING_TOOL"), "Trading Tool")

    def test_unmapped_party_falls_back_to_raw_compid(self):
        # Venues aren't enumerated in [parties] -- too many to maintain --
        # so an unmapped CompID must render as itself, not error or vanish.
        self.assertEqual(self.settings.party_name("TWB"), "TWB")
        self.assertEqual(self.settings.party_name("SOME_NEW_VENUE_42"), "SOME_NEW_VENUE_42")

    def test_unknown_tag_falls_back_to_number(self):
        self.assertEqual(self.settings.tag_name(99999), "99999")

    def test_msgtype_lookup(self):
        self.assertEqual(self.settings.msgtype_name("D"), "NewOrderSingle")
        self.assertEqual(self.settings.msgtype_name("8"), "ExecutionReport")

    def test_missing_config_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_config("/no/such/config.ini")


class SeverityTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_config(CONFIG_PATH)

    def test_bands(self):
        warn = self.settings.latency_warn_ms
        crit = self.settings.latency_critical_ms
        self.assertEqual(classify(0, self.settings), "good")
        self.assertEqual(classify(warn - 0.01, self.settings), "good")
        self.assertEqual(classify(warn, self.settings), "warning")
        self.assertEqual(classify(crit - 0.01, self.settings), "warning")
        self.assertEqual(classify(crit, self.settings), "critical")


class ExtractMessagesTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_config(CONFIG_PATH)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.log_dir = Path(self.tmpdir.name)

    def _write(self, name: str, lines: list[str]) -> Path:
        path = self.log_dir / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_cross_file_merge_is_time_sorted_not_file_order(self):
        # client.log lists the RECV (later) before BBG's SEND (earlier) --
        # simulates two independently-written files handed to grep out of order.
        client = self._write(
            "client.log",
            ["2026-08-05T09:30:00.200000 RECV 35=S|49=BBG|56=CLIENT|131=Q1"],
        )
        venue = self._write(
            "venue.log",
            ["2026-08-05T09:30:00.100000 SEND 35=R|49=CLIENT|56=BBG|131=Q1"],
        )
        result = extract_messages([client, venue], "Q1", self.settings)
        self.assertEqual(result.lines_matched, 2)
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[0].msg_type, "R")  # earlier timestamp first
        self.assertEqual(result.messages[1].msg_type, "S")

    def test_substring_match_excludes_unrelated_ids(self):
        path = self._write(
            "client.log",
            [
                "2026-08-05T09:30:00.000000 SEND 35=R|49=CLIENT|56=IG|131=Q1",
                "2026-08-05T09:30:00.001000 SEND 35=R|49=CLIENT|56=IG|131=Q2",
            ],
        )
        result = extract_messages([path], "Q1", self.settings)
        self.assertEqual(len(result.messages), 1)
        self.assertEqual(result.messages[0].get(131), "Q1")

    def test_tag_restricted_match_avoids_false_substring_hit(self):
        # "Q1" appears inside the Text(58) field of an unrelated message --
        # a plain substring grep would wrongly include it; tag=117 shouldn't.
        path = self._write(
            "client.log",
            [
                "2026-08-05T09:30:00.000000 SEND 35=R|49=CLIENT|56=IG|117=Q1",
                "2026-08-05T09:30:00.001000 SEND 35=8|49=IG|56=CLIENT|117=Q9|58=ref Q1 elsewhere",
            ],
        )
        result = extract_messages([path], "Q1", self.settings, tag=117)
        self.assertEqual(len(result.messages), 1)
        # excluded by --tag, not a parse failure -- must not show up as a skip
        self.assertEqual(result.skipped, [])

    def test_missing_file_is_skipped_not_fatal(self):
        result = extract_messages([self.log_dir / "nope.log"], "Q1", self.settings)
        self.assertEqual(result.messages, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("not found", result.skipped[0])

    def test_malformed_line_is_skipped_not_fatal(self):
        path = self._write("client.log", ["this is not a valid log line but has Q1 in it"])
        result = extract_messages([path], "Q1", self.settings)
        self.assertEqual(result.messages, [])
        # matched as a candidate (grep would have found it too) but reported,
        # not silently discarded
        self.assertEqual(result.lines_matched, 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("client.log:1", result.skipped[0])

    def test_bad_timestamp_is_reported_in_skipped(self):
        path = self._write("client.log", ["not-a-timestamp SEND 35=R|49=CLIENT|56=IG|131=Q1"])
        result = extract_messages([path], "Q1", self.settings)
        self.assertEqual(result.messages, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("timestamp", result.skipped[0])

    def test_deduplicate_prefers_send_record(self):
        client = self._write(
            "client.log",
            ["2026-08-05T09:30:00.003000 RECV 35=D|34=7|49=CLIENT|56=IG|131=Q1"],
        )
        venue = self._write(
            "venue.log",
            ["2026-08-05T09:30:00.000000 SEND 35=D|34=7|49=CLIENT|56=IG|131=Q1"],
        )
        result = extract_messages([client, venue], "Q1", self.settings)
        self.assertEqual(len(result.messages), 2)
        flow = deduplicate_by_message(result.messages)
        self.assertEqual(len(flow), 1)
        self.assertEqual(flow[0].direction, "SEND")

    def test_dedup_never_merges_distinct_messages_missing_seqnum(self):
        # No tag 34 (MsgSeqNum) on either line -- the safety net must treat
        # them as distinct rather than risk collapsing two different messages
        # into one and silently losing data.
        client = self._write(
            "client.log",
            [
                "2026-08-05T09:30:00.000000 SEND 35=R|49=CLIENT|56=IG|131=Q1|55=EUR/USD",
                "2026-08-05T09:30:00.001000 SEND 35=R|49=CLIENT|56=IG|131=Q1|55=GBP/USD",
            ],
        )
        result = extract_messages([client], "Q1", self.settings)
        flow = deduplicate_by_message(result.messages)
        self.assertEqual(len(flow), 2)


class ComputeKpisTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_config(CONFIG_PATH)

    def _msg(self, ts: str, sender: str, target: str, **tags) -> FixMessage:
        parsed = {35: tags.pop("msg_type"), 49: sender, 56: target}
        parsed.update(tags)
        return FixMessage(
            log_timestamp=datetime.fromisoformat(ts),
            direction="SEND",
            source_file="test.log",
            line_no=1,
            tags=parsed,
        )

    def test_empty_flow(self):
        kpis = compute_kpis([], "Q1", self.settings)
        self.assertEqual(kpis["message_count"], 0)
        self.assertIn("warnings", kpis)

    def test_hop_latency_and_severity(self):
        messages = [
            self._msg("2026-08-05T09:30:00.000", "CLIENT", "IG", msg_type="R"),
            self._msg("2026-08-05T09:30:00.500", "IG", "CLIENT", msg_type="S"),  # 500ms -> critical
        ]
        kpis = compute_kpis(messages, "Q1", self.settings)
        self.assertEqual(kpis["message_count"], 2)
        self.assertEqual(len(kpis["hop_latencies"]), 1)
        self.assertEqual(kpis["hop_latencies"][0]["severity"], "critical")
        self.assertTrue(any("critical" in w for w in kpis["warnings"]))

    def test_quote_response_milestone(self):
        messages = [
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.000"),
                direction="SEND", source_file="t", line_no=1,
                tags={35: "R", 49: "CLIENT", 56: "IG", 131: "Q1"},
            ),
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.050"),
                direction="SEND", source_file="t", line_no=2,
                tags={35: "S", 49: "IG", 56: "CLIENT", 131: "Q1"},
            ),
        ]
        kpis = compute_kpis(messages, "Q1", self.settings)
        self.assertIn("quote_response_IG", kpis["milestones"])
        self.assertAlmostEqual(kpis["milestones"]["quote_response_IG"]["latency_ms"], 50.0)


class SequenceDiagramTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_config(CONFIG_PATH)

    def test_escapes_hostile_symbol_field(self):
        # Symbol(55) is rendered as free text under the arrow -- must be
        # escaped, since it ultimately comes from untrusted log content.
        messages = [
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.000"),
                direction="SEND", source_file="t", line_no=1,
                tags={35: "R", 49: "TRADING_TOOL", 56: "RTMA", 55: "<script>alert(1)</script>"},
            ),
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.050"),
                direction="SEND", source_file="t", line_no=2,
                tags={35: "S", 49: "RTMA", 56: "TRADING_TOOL"},
            ),
        ]
        svg = build_sequence_diagram_svg(messages, self.settings)
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)
        self.assertIn("Trading Tool", svg)  # party display name from config.ini

    def test_empty_flow_returns_placeholder(self):
        svg = build_sequence_diagram_svg([], self.settings)
        self.assertIn("No messages", svg)


class SampleDataTests(unittest.TestCase):
    def test_generate_sample_logs_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            written = generate_sample_logs(log_dir, venue="TWB", seed=1)
            self.assertEqual(len(written), 3)
            client_content = (log_dir / "client_leg.log").read_text(encoding="utf-8")
            self.assertIn(DEFAULT_QUOTE_ID, client_content)

            settings = load_config(CONFIG_PATH)
            result = extract_messages(list(written.values()), DEFAULT_QUOTE_ID, settings)
            # market_leg.log and market_dump.log both capture the venue-facing
            # leg -- 15 raw lines (5 client-leg x1 + 5 market-leg x2).
            self.assertEqual(len(result.messages), 15)
            self.assertEqual(result.skipped, [])
            flow = deduplicate_by_message(result.messages)
            self.assertEqual(len(flow), 10)
            kpis = compute_kpis(flow, DEFAULT_QUOTE_ID, settings)
            self.assertEqual(kpis["message_count"], 10)
            self.assertEqual(set(kpis["parties"]), {"Trading Tool", "RTMA", "TWB"})
            self.assertIn("quote_response_TWB", kpis["milestones"])
            self.assertIn("ack_to_fill_TWB", kpis["milestones"])
            self.assertEqual(kpis["milestones"]["ack_to_fill_TWB"]["severity"], "critical")

    def test_different_venue_is_isolated_per_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            written = generate_sample_logs(log_dir, venue="BGG", seed=1)
            settings = load_config(CONFIG_PATH)
            result = extract_messages(list(written.values()), DEFAULT_QUOTE_ID, settings)
            flow = deduplicate_by_message(result.messages)
            kpis = compute_kpis(flow, DEFAULT_QUOTE_ID, settings)
            # BGG has no [parties] entry -- must fall back to the raw CompID.
            self.assertIn("BGG", kpis["parties"])
            self.assertIn("quote_response_BGG", kpis["milestones"])


class RobustnessTests(unittest.TestCase):
    """Proves the pipeline degrades gracefully on data config.ini knows
    nothing about: a new venue/party, a non-standard MsgType, and custom
    tags -- none of them registered anywhere in config.ini."""

    def setUp(self):
        self.settings = load_config(CONFIG_PATH)

    def test_unmapped_tags_venue_and_msgtype_do_not_crash(self):
        messages = [
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.000"),
                direction="SEND", source_file="t", line_no=1,
                tags={35: "ZZ", 49: "FOO_TOOL", 56: "BAR_GATEWAY", 131: "Q1", 5001: "custom-a"},
            ),
            FixMessage(
                log_timestamp=datetime.fromisoformat("2026-08-05T09:30:00.040"),
                direction="SEND", source_file="t", line_no=2,
                tags={35: "ZZ", 49: "BAR_GATEWAY", 56: "XYZ_VENUE", 131: "Q1", 5002: "custom-b"},
            ),
        ]
        kpis = compute_kpis(messages, "Q1", self.settings)
        self.assertEqual(kpis["message_count"], 2)
        self.assertEqual(set(kpis["parties"]), {"FOO_TOOL", "BAR_GATEWAY", "XYZ_VENUE"})
        # "ZZ" isn't in [msgtype] -- falls back to the raw code, doesn't vanish.
        self.assertIn("ZZ", kpis["messages_by_type"])
        # No R/S/D/8 pattern in this data -- milestones are simply empty, not an error.
        self.assertEqual(kpis["milestones"], {})
        # Custom/proprietary tags aren't in [tags] -- fall back to the tag number.
        self.assertEqual(self.settings.tag_name(5001), "5001")

        svg = build_sequence_diagram_svg(messages, self.settings)
        self.assertIn("FOO_TOOL", svg)
        self.assertIn("XYZ_VENUE", svg)

        html = render_html_report(kpis, messages, self.settings, {}, ["t"])
        self.assertIn("FOO_TOOL", html)
        self.assertIn("No named milestones", html)


if __name__ == "__main__":
    unittest.main()
