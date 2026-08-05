# fixanalyser

Built for a market access team sitting between the trading tool and the
market: extracts a single FIX message flow (by QuoteReqID, ClOrdID, or any
other correlation id) as it passes through the gateway (**RTMA**) to **one**
venue, merges and time-sorts it, computes latency KPIs, and renders an HTML
report with a sequence diagram between trading tool, RTMA and that venue.

Standard library only, except **matplotlib** for the two latency/volume
charts, left at matplotlib's own default style (the sequence diagram itself
is hand-built SVG, no plotting library involved). Everything runs inside the
project's `.venv` -- nothing is installed system-wide.

## Why this exists

Diagnosing a single trade or quote in a bank's FIX infrastructure today looks
like:

```
grep QR2026080500511 /var/log/rtma/client_leg.log /var/log/rtma/market_leg.log
```

That gives you the right lines, but not the right *order* -- each source file
is only chronological with respect to itself, so concatenated grep output
across several independently-written logs is not wall-clock order. This tool
does the extraction, the merge-sort, and turns the result into something a
market access engineer or a post-incident review can actually read.

## Topology

Every analysis is one flow, through RTMA, to **one venue** -- Tradeweb and
Bloomberg (or any other venue) are investigated in separate runs, not fanned
out into one diagram:

```
Trading Tool  <-->  RTMA (us)  <-->  Venue (one at a time: TWB, BGG, ...)
```

RTMA is a relay: a QuoteRequest arriving from the trading tool and the
QuoteRequest RTMA forwards to the venue are two distinct wire messages (two
different sessions, two different MsgSeqNum streams), so the report shows
both hops. Milestones are computed **per leg** (e.g. `quote_response_RTMA` vs
`quote_response_TWB`) so you can tell straight away whether latency sits in
RTMA or on the venue side.

## Project layout

```
config/config.ini    FIX tag/enum dictionary, CompID -> display name, latency thresholds
data/                 your logs (grepped or raw), + the per-id merged audit trail (JSONL)
output/<id>/          one self-contained folder per analyzed id: kpis.json, report.html, img/*.png
src/main.py           CLI entrypoint
src/fixanalyser/      the library
tests/                unittest suite
```

`data/` is a working directory, not a permanent archive: put whatever `*.log`
/ `*.log.gz` files you're investigating in there (see **Workflow** below),
and the tool also writes its own `<id>.jsonl` audit trail alongside them.
`output/` is the deliverable -- one folder per id, never overwritten by a
different id.

## Setup

```bash
python3 -m venv .venv          # already created in this repo
.venv/bin/pip install -r requirements.txt
```

## Workflow

This matches how you'd actually use it against production logs: grep your
quote id out of wherever the real logs live, copy the result into `data/`,
then run `analyze` against it.

```bash
grep QR2026080500511 /var/log/rtma/*.log > data/QR2026080500511_extract.log
.venv/bin/python src/main.py analyze --id QR2026080500511
open output/QR2026080500511/report.html
```

`analyze` defaults to searching every `*.log`/`*.log.gz` file under `data/`
(pass `--logs` for explicit files instead). It re-applies the `--id` match
itself rather than trusting your grep blindly -- harmless if your file is
already fully filtered, and it means a broader or slightly-off external grep
still only surfaces the one flow you asked for.

## Quick start (no real logs yet)

```bash
.venv/bin/python src/main.py generate-sample --venue TWB
.venv/bin/python src/main.py analyze --id QR2026080500511
open output/QR2026080500511/report.html
```

The sample models one RFQ relayed through RTMA to Tradeweb: QuoteRequest in,
a Quote back, a trade, an ack, then a fill that arrives slowly (to trigger a
critical-latency flag) -- interleaved with a second, unrelated RFQ (different
id) that gets rejected, to prove the id search doesn't leak unrelated flows
into the report. Run it again with `--venue BGG` to see the other venue as
its own, separate investigation (`analyze` still targets one venue's logs at
a time). `--data-dir` lets `generate-sample` write elsewhere if you don't
want to overwrite an existing `data/`.

Run `.venv/bin/python src/main.py --help` / `analyze --help` for the full
flag list, including `--tag` to restrict matching to one specific FIX tag
instead of a plain substring search.

## Reliability: will this miss or misattribute data?

This is a diagnostic tool for a production trading system, so it's worth
being precise about where data could theoretically be lost, and what's done
about each:

1. **Extraction reads every file start to end, no early exit.** Every line
   containing the id becomes a candidate; nothing is skipped because a match
   was "good enough" or came late in a large file.
2. **A candidate line that fails to parse is never silently discarded.** It's
   logged as a warning *and* recorded in `kpis.json` → `data_quality.skipped`
   and shown in the report's Data Quality section, with the file, line
   number, and reason. If that count is ever non-zero, you'll see it before
   you see anything else.
3. **Deduplication only ever collapses messages that are provably the same
   wire message**, identified by (SenderCompID, TargetCompID, MsgSeqNum,
   MsgType) -- MsgSeqNum is a required FIX header field, unique and strictly
   increasing per session, so two different messages cannot legitimately
   share that key. If a log line is ever missing MsgSeqNum regardless (a
   non-conformant source), that message is deliberately *never* merged with
   anything -- the failure mode is a harmless duplicate row in the report,
   never a message silently disappearing. (See
   `test_dedup_never_merges_distinct_messages_missing_seqnum` in the test
   suite.)
4. **The report states its own completeness.** The Data Quality section
   shows, for every run: lines matched (the same count `grep -c` would give
   you), how many were parsed, how many logical messages that collapsed to,
   and how many were excluded and why. Nothing is asserted in prose that
   isn't also a number you can check.

The one thing that *isn't* built in: if a gateway re-keys the correlation id
per leg (rather than carrying it through unchanged, as the sample data does),
`--id` would need to target a different value per leg, or extraction would
need a two-stage id lookup. Flagged in **Known simplifications** below, since
there's no real sample yet to confirm whether that applies here.

## Will it work with different tags, venues, message types?

Yes -- nothing about a specific venue, CompID, or custom tag is hardcoded.
The party lanes in the sequence diagram, the message-type breakdown, and the
message counts are all derived directly from whatever's in the log data; any
tag, MsgType, or CompID not listed in `config.ini` simply renders as its raw
value instead of a friendly label (see **config.ini** below). The one place
that *does* assume standard FIX semantics is the optional "milestones"
enrichment (quote response time, order ack, fill latency), which looks for
the standard MsgType codes (`R`/`S`/`D`/`8`) and ExecType (`0`/`F`) -- these
are protocol-level constants, not venue customizations, so they hold across
any standard-conformant venue. A flow that doesn't match that shape (a
non-RFQ workflow, a venue with a non-standard dialect) still extracts, sorts,
deduplicates, and renders a full sequence diagram and hop-latency chart --
it just reports zero milestones rather than erroring.
`RobustnessTests.test_unmapped_tags_venue_and_msgtype_do_not_crash` in the
test suite exercises exactly this: unmapped CompIDs, an unmapped MsgType, and
custom proprietary tags outside any range in `config.ini`, asserting the full
pipeline (KPIs, diagram, HTML) still renders correctly.

## Assumptions about the log format

There's no real log sample available, so this was built against the most
common convention for FIX engine logs and should be adjusted in
`fixanalyser/extract.py` / `config.ini` once real samples exist:

```
<capture timestamp> <direction token> <tag>=<value><delim><tag>=<value>...
2026-08-05T09:30:00.095 RECV 8=FIX.4.4|9=000|35=S|49=TWB|56=RTMA|52=20260805-09:30:00.095|117=TWB-Q-1|...
```

- The leading timestamp is the **local capture time** the logging engine
  wrote before the message -- this is what the merge-sort orders on, not
  tag 52 (SendingTime), since capture time is what actually varies between
  independent log files.
- The direction token can be anything uppercase (`SEND`/`RECV` for RTMA's own
  logs, `TAP` for a passive market-data capture in the sample data, or
  whatever your own log format uses) -- it's read but only used as a
  tie-breaker when the same message was captured more than once.
- The field delimiter is auto-detected per line (SOH `\x01`, `|`, or `^`),
  since logging engines commonly substitute SOH with a printable character.
- `config.ini` → `[general] log_timestamp_format` controls how the leading
  timestamp is parsed (`strptime` format). Change it to match your engine.

## config.ini

Everything domain-specific lives here, not in code -- and every lookup falls
back to the raw value when it isn't listed, so **nothing has to be
exhaustively enumerated**: an unmapped tag shows as its number, an unmapped
MsgType/Side/OrdStatus/ExecType shows as its raw code, an unmapped CompID
(a venue you haven't bothered to add) shows as itself. With potentially many
venues and venue-specific tags, only add a row where a friendlier label is
actually worth the upkeep. `config/config.ini` deliberately leaves the sample
venue's CompID (`TWB`) unmapped in `[parties]` to demonstrate this -- the
report still renders it fine, just as the raw `TWB`.

- `[tags]` -- FIX tag number → field name, for readable KPIs/diagram labels.
- `[msgtype]`, `[side]`, `[ordstatus]`, `[exectype]` -- enum code → label.
- `[parties]` -- CompID → display name shown in the sequence diagram.
- `[kpi]` -- `latency_warn_ms` / `latency_critical_ms`, the thresholds every
  latency measurement (hop-to-hop and named milestones) is scored against.

## Output

- `output/<id>/kpis.json` -- message counts by party/type, the flow's time
  window, hop-by-hop latency with severity, named milestones **per leg**
  (RTMA's own response/ack/fill time vs the venue's), a `data_quality` block
  (see **Reliability** above), and a flat list of threshold breaches. Meant
  to be machine-read (alerting, trend tracking) independently of the HTML
  report.
- `output/<id>/img/*.png` -- hop latency (coloured by severity -- the one
  intentional colour choice; everything else is matplotlib's default style)
  and message volume by party.
- `output/<id>/report.html` -- self-contained (no external CSS/JS/fonts, so
  it opens on an air-gapped desk): a stat-tile summary, a Data Quality
  section, the sequence diagram, the two charts, and detail tables for
  milestones, hops, per-party/per-type counts and warnings.

Each id gets its own folder, so investigating several quote ids never
overwrites an earlier report.

## Why `data/<id>.jsonl` and not `<id>.json`?

JSON Lines: one complete, independent JSON object per line, rather than one
big array. It's used for the raw audit trail (every matched line, before
dedup) because that's structurally a *log* -- a stream of independent
records -- not a single document:

- Grep/tail/`wc -l` work on it exactly like the original logs do, which
  matches how this data is actually inspected.
- Each line stands on its own; a partial write or a concatenation of two runs
  still leaves every complete line usable, whereas a single malformed
  `]` at the end of a big JSON array invalidates the entire file.

`kpis.json`, in contrast, *is* one JSON object -- a single flow's summary --
so plain JSON is the right fit there: it's read as one whole document, not
streamed line by line.

## Testing

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Covers FIX body parsing, config loading (including the case-sensitivity trap
in `configparser` that would otherwise break CompID lookups, and the
raw-value fallback for unmapped CompIDs/tags/MsgTypes), cross-file
time-sorting, id matching, the dedup safety net for a missing MsgSeqNum,
KPI/severity calculation per leg, SVG output escaping, and full-pipeline
robustness against venues/tags/message types `config.ini` has never seen.

## Known simplifications

- Sample logs are illustrative, not byte-accurate FIX: `BodyLength(9)` and
  `CheckSum(10)` are placeholders, not computed.
- The correlation id (QuoteReqID) is modelled as carried unchanged across
  both legs. A real gateway may re-key ids per session and keep an internal
  cross-reference -- if so, `--tag`/`--id` may need to target a different tag
  per leg, or the extraction would need a two-stage id lookup. Not built here
  since there's no real sample to confirm the behaviour against.
- The HTML report is a single (light) theme -- the charts are static PNGs,
  which can't repaint for a dark-mode toggle, so the page doesn't attempt one.
