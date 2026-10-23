# Extraction eval: synthetic

Run 17 Oct 2026 by `eval/run_eval.py`, split `all`: 33 labelled messages (33 scored). Model `gpt-6.1-sol`, prompt `extract_v4`, pipeline `0.6.2`, config `2aca4d0ad339`, pricing sheet `213d931b1d29`, demand `to_purchase.csv`, labels `73866eb0ee5d`. Aggregates only; each difference is listed in `data/out/eval_synthetic_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 33/33 (100%) | 100% |
| Offer detection recall | 26/26 (100%) | ≥ 95% |
| Offer detection precision | 26/27 (96%) | report |
| Item recall | 30/30 (100%) | ≥ 95% |
| Item precision | 30/31 (97%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 30/30 (100%) | ≥ 95% |
| Quantity exact | 29/30 (97%) | ≥ 95% |
| Intent accuracy | 29/31 (94%) | report |
| Outcome agreement (matched items) | 30/30 (100%) | report |
| Escalation rate (extracted items) | 5/31 (16%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $0.0886 for 33 messages (31 LLM calls), $0.269 per 100 messages | report |
| Latency (seconds per LLM call) | median 3.9 s, max 10.8 s (31 of 31 calls timed) | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 30/30 (100%) | ≥ 90% |
| model | 30/30 (100%) | ≥ 90% |
| cpu_tier | 30/30 (100%) | ≥ 90% |
| cpu_gen | 30/30 (100%) | ≥ 90% |
| ram_gb | 30/30 (100%) | ≥ 90% |
| storage_gb | 30/30 (100%) | ≥ 90% |
| screen_in | 30/30 (100%) | ≥ 90% |
| condition | 29/30 (97%) | ≥ 90% |
| device_type | 30/30 (100%) | report |
| ram_type | 30/30 (100%) | report |
| storage_type | 30/30 (100%) | report |
| touch | 30/30 (100%) | report |
| gpu | 30/30 (100%) | report |
| working | 30/30 (100%) | report |
| gst_terms | 29/30 (97%) | report |
| qty | 29/30 (97%) | ≥ 95% |
| price | 30/30 (100%) | ≥ 95% |
| price_kind | 30/30 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| details_answer | 4/5 (80%) |
| new_offer | 21/21 (100%) |
| other | 1/2 (50%) |
| price_revision | 1/1 (100%) |
| question | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | above_band | ask_njt | at_or_below_target | incomplete | large_lot | near_target | needs_human | not_in_demand |
|---|---|---|---|---|---|---|---|---|
| above_band | 2 |  |  |  |  |  |  |  |
| ask_njt |  | 1 |  |  |  |  |  |  |
| at_or_below_target |  |  | 1 |  |  |  |  |  |
| incomplete |  |  |  | 17 |  |  |  |  |
| large_lot |  |  |  |  | 3 |  |  |  |
| near_target |  |  |  |  |  | 1 |  |  |
| needs_human |  |  |  |  |  |  | 1 |  |
| not_in_demand |  |  |  |  |  |  |  | 4 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | intent other read as acceptance | 1 | e1f7d78df4 | | |
| 2 | intent details_answer read as price_revision | 1 | 15bfb551fd | | |
| 3 | condition: filled in, not stated | 1 | 1d5e2acfa4 | | |
| 4 | gst_terms: filled in, not stated | 1 | 1d5e2acfa4 | | |
| 5 | qty: filled in, not stated | 1 | 1d5e2acfa4 | | |
| 6 | not an offer, read as one | 1 | 9eb9f3910c | | |
| 7 | item extra | 1 | 9eb9f3910c | | |

## Counts

- messages: 33
- covered: 33
- items extracted (all): 31
- items escalated: 5
- intents: 31
- intents right: 29
- gold offers: 26
- extracted offers: 27
- offers found: 26
- gold items: 30
- extracted items: 31
- matched items: 30
- price exact: 30
