# Analysis: the daily tables

The agent's data capture is shaped every night into 13 tables (`njt/shaping.py`), one folder per table and day:
`shaped/v1/<table>/date=YYYY-MM-DD/part-0.jsonl.gz`, in the capture bucket and in `<capture.dir>` on the server.
A day is India time. Each night re-shapes the last 7 days, so late read receipts and buyers' edits land on their day.

| Folder | What it holds |
|---|---|
| `athena/tables.sql` | The 13 tables for Athena: JSON lines, partitioned by date with partition projection (no crawler) |
| `duckdb/setup.sql` | The same 13 tables as DuckDB views over a downloaded copy |
| `views/*.sql` | Eight standard views; each runs unchanged in Athena and in DuckDB |

Both table files are generated from one schema: `uv run python -m purchase_agent.njt.shaping --sql athena` (or `duckdb`).
Regenerate them when a table gains a column.

## The views

| View | Answers |
|---|---|
| `price_guide` | Per configuration and week: quotes, traders, low / p25 / median / p75 / high, against NJT's target. Only prices traders stated (nothing assumed, nothing NJT named first) |
| `supply_board` | Per configuration, grade and week: offers, units, suppliers, lots |
| `requirement_progress` | Per To Purchase line: offers, units, best price against target, first offer, units Winning |
| `trader_scorecard` | Per trader: active days, messages, offers, units, reply speed, how offers ended, a person's touches |
| `funnel` | Per week: requirement messages sent, delivered, seen, replied; offers, priced, Winning, Lost, with a person |
| `communication` | Per week: messages by direction, format and language; length; forwards; the agent's reply time |
| `agent_health` | Per day: coverage, chats with no person, escalations, approvals, edits, takeovers, AI calls and cost, speed |
| `weekly_digest` | The week in one row |

## Athena

1. Athena, with the query result location `s3://BUCKET/athena-results/` (the reader user may write only there).
2. `CREATE DATABASE njt_capture;` then select it.
3. Run `athena/tables.sql`, with `BUCKET` replaced by the bucket's name.
4. Run each file in `views/`.
5. Query, for example `SELECT * FROM price_guide ORDER BY week DESC, quotes DESC LIMIT 50;`

## DuckDB on a laptop

1. Copy the tables down: `aws s3 sync s3://BUCKET/shaped/ ./shaped/` (with the reader user's key).
2. In that folder: `duckdb capture.duckdb`, then `.read <repo>/analysis/duckdb/setup.sql`, then `.read` each file
   in `views/`.
3. Query as in Athena. `setup.sql` names DuckDB's `approx_quantile` as `approx_percentile`, Athena's name, so the
   views are the same text in both.
