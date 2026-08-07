# fixanalyser

Extracts a single FIX message flow (by QuoteReqID, ClOrdID, or any other
correlation id) from raw gateway logs, time-sorts it across files, and
renders it as an HTML sequence diagram between trading tool, RTMA (the
gateway) and one venue.

Standard library only -- no dependencies to install, but everything still
runs inside the project's `.venv` rather than system Python. The diagram is
hand-built SVG, no plotting library involved.

## Why this exists

Diagnosing a single trade or quote today looks like:

```
grep QR2026080500511 /var/log/rtma/client_leg.log /var/log/rtma/market_leg.log
```

That gives you the right lines, but not the right *order* -- each log file is
only chronological with respect to itself, so concatenated grep output across
several independently-written logs isn't wall-clock order. This tool does the
extraction, the merge-sort, and turns the result into a diagram you can
actually read.

```
Trading Tool  <-->  RTMA (us)  <-->  Venue (one at a time: TWB, BGG, ...)
```

RTMA is a relay, so a QuoteRequest arriving from the trading tool and the one
RTMA forwards to the venue are two distinct wire messages -- the diagram shows
both hops, so you can tell whether latency sits in RTMA or on the venue side.

## Setup

```bash
python3 -m venv .venv   # already created in this repo -- nothing to install into it
```

## Quick start

```bash
.venv/bin/python src/main.py generate-sample --venue TWB
.venv/bin/python src/main.py analyze --id QR2026080500511
open output/QR2026080500511/report.html
```

The sample models one RFQ relayed through RTMA to Tradeweb: QuoteRequest in, a
Quote back, an order, an ack, then a fill that arrives slowly (to show a
critical-latency badge on the diagram) -- interleaved with a second, unrelated
RFQ that gets rejected, to prove the id search doesn't leak unrelated flows
in. Run again with `--venue BGG` to see the other venue as its own,
separate investigation.

## Real usage

```bash
grep QR2026080500511 /var/log/rtma/*.log > data/QR2026080500511_extract.log
.venv/bin/python src/main.py analyze --id QR2026080500511
open output/QR2026080500511/report.html
```

`analyze` defaults to searching every `*.log`/`*.log.gz` file under `data/`
(pass `--logs` for explicit files instead), and re-applies the `--id` match
itself rather than trusting your grep blindly. `--tag` restricts matching to
one specific FIX tag instead of a plain substring search. Run `--help` for
the full flag list.

## Project layout

```
config/config.ini    FIX tag/enum dictionary, CompID -> display name, latency thresholds
data/                 your logs (grepped or raw), + the per-id merged audit trail (JSONL)
output/<id>/report.html   the sequence diagram for that id
src/main.py           CLI entrypoint
src/fixanalyser/      the library
tests/                unittest suite
```

Each id gets its own `output/<id>/` folder, so investigating several ids
never overwrites an earlier report.

## Won't this miss or misattribute data?

- **Every file is read start to end**, no early exit -- a match late in a
  large file is never missed.
- **A line that fails to parse is never silently dropped.** It's logged and
  shown in the report as a warning, with file, line number, and reason.
- **Deduplication only collapses messages that are provably the same wire
  message** -- (SenderCompID, TargetCompID, MsgSeqNum, MsgType). If a line is
  ever missing MsgSeqNum, it's kept as its own entry rather than risk merging
  two different messages -- the failure mode is a harmless duplicate row,
  never a message disappearing.

The one thing that *isn't* handled: if a gateway re-keys the correlation id
per leg (rather than carrying it through unchanged, as the sample data does),
`--id`/`--tag` would need to target a different value per leg.

## config.ini

Everything domain-specific lives here, not in code, and every lookup falls
back to the raw value when it isn't listed -- an unmapped tag shows as its
number, an unmapped CompID shows as itself. Only add a row where a friendlier
label is worth the upkeep.

- `[tags]` -- FIX tag number -> field name.
- `[msgtype]`, `[side]`, `[ordstatus]`, `[exectype]` -- enum code -> label.
- `[parties]` -- CompID -> display name shown in the sequence diagram.
- `[latency]` -- `latency_warn_ms` / `latency_critical_ms`: the gap between
  consecutive messages in the diagram is flagged with a badge at or above
  these thresholds.

## Assumptions about the log format

There's no real log sample available, so this was built against the most
common convention for FIX engine logs -- adjust `fixanalyser/extract.py` /
`config.ini` once real samples exist:

```
<capture timestamp> <direction token> <tag>=<value><delim><tag>=<value>...
2026-08-05T09:30:00.095 RECV 8=FIX.4.4|9=000|35=S|49=TWB|56=RTMA|52=20260805-09:30:00.095|117=TWB-Q-1|...
```

- The leading timestamp is the **local capture time** the logging engine
  wrote before the message -- this is what the merge-sort orders on, not tag
  52 (SendingTime), since capture time is what actually varies between
  independent log files.
- The field delimiter is auto-detected per line (SOH `\x01`, `|`, or `^`).
- `config.ini` -> `[general] log_timestamp_format` controls how the leading
  timestamp is parsed (`strptime` format).

## Output

- `output/<id>/report.html` -- self-contained (no external CSS/JS/fonts, so
  it opens on an air-gapped desk): the sequence diagram, plus a note about any
  lines that matched the id but couldn't be parsed.
- `data/<id>.jsonl` -- every matched raw log line, merged and time-sorted,
  one JSON object per line -- an audit trail independent of any later
  deduplication choice.

## Testing

```bash
.venv/bin/python -m unittest discover -s tests -v
```

## Known simplifications

- Sample logs are illustrative, not byte-accurate FIX: `BodyLength(9)` and
  `CheckSum(10)` are placeholders, not computed.
- The correlation id is modelled as carried unchanged across both legs -- see
  **Won't this miss or misattribute data?** above.
- The HTML report is a single (light) theme.
