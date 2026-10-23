# Extraction eval: dev_sol_low_v8

Run 22 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (279 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v8`, pipeline `0.11.0`, config `22c15df5ab11`, pricing sheet `56cd5a358696`, demand `2026-10-22T0552Z_08766e17976d.json (08766e17976d)`, labels `d62ec25897af`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v8_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 172/172 (100%) | ≥ 95% |
| Offer detection precision | 172/173 (99%) | report |
| Item recall | 262/262 (100%) | ≥ 95% |
| Item precision | 262/263 (100%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 256/256 (100%) | ≥ 95% |
| Quantity exact | 256/256 (100%) | ≥ 95% |
| Intent accuracy | 257/262 (98%) | report |
| Asks: same kinds as the labels (messages with text) | 278/279 (100%) | report |
| Outcome agreement (matched items) | 261/262 (100%) | report |
| Escalation rate (extracted items) | 55/286 (19%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.2391 for 300 messages (300 LLM calls), $0.413 per 100 messages | report |
| Latency (seconds per LLM call) | median 5.2 s, max 26.9 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 231, max 2121 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 256/256 (100%) | ≥ 90% |
| model | 256/256 (100%) | ≥ 90% |
| cpu_tier | 256/256 (100%) | ≥ 90% |
| cpu_gen | 256/256 (100%) | ≥ 90% |
| ram_gb | 256/256 (100%) | ≥ 90% |
| storage_gb | 256/256 (100%) | ≥ 90% |
| screen_in | 256/256 (100%) | ≥ 90% |
| condition | 256/256 (100%) | ≥ 90% |
| device_type | 254/256 (99%) | report |
| ram_type | 256/256 (100%) | report |
| storage_type | 256/256 (100%) | report |
| touch | 256/256 (100%) | report |
| gpu | 256/256 (100%) | report |
| working | 256/256 (100%) | report |
| gst_terms | 256/256 (100%) | report |
| qty | 256/256 (100%) | ≥ 95% |
| price | 256/256 (100%) | ≥ 95% |
| price_kind | 256/256 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/1 (100%) |
| decline | 3/3 (100%) |
| details_answer | 9/9 (100%) |
| new_offer | 165/165 (100%) |
| other | 52/56 (93%) |
| price_revision | 2/2 (100%) |
| question | 25/26 (96%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 10/10 (100%) | 10/10 (100%) |
| our_price | 11/11 (100%) | 11/11 (100%) |
| payment_pickup_po | 11/11 (100%) | 11/12 (92%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 44 |  |  |  |
| incomplete |  | 149 |  | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 67 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | intent other read as details_answer | 2 | 7deef4ba87 | | |
| 2 | intent other read as question | 2 | 39fb4650d7 | | |
| 3 | device_type: missed | 2 | 7a33f741ac | | |
| 4 | not an offer, read as one | 1 | 7deef4ba87 | | |
| 5 | item extra | 1 | 7deef4ba87 | | |
| 6 | intent question read as other | 1 | 7385e4ccc3 | | |
| 7 | ask payment_pickup_po: extra | 1 | 230a533fac | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 286
- items escalated: 55
- intents: 262
- intents right: 257
- asks messages: 279
- asks exact: 278
- gold offers: 172
- extracted offers: 173
- offers found: 172
- gold items: 262
- extracted items: 263
- matched items: 262
- price exact: 256
- unclear items (fields not scored): 6
- unclear (not scored): 21
- revisions (items not scored): 2
