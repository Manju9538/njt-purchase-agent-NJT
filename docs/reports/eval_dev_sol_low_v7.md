# Extraction eval: dev_sol_low_v7

Run 21 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (281 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v7`, pipeline `0.11.0`, config `22c15df5ab11`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `90cf8730a4f2`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v7_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 173/173 (100%) | ≥ 95% |
| Offer detection precision | 173/175 (99%) | report |
| Item recall | 263/264 (100%) | ≥ 95% |
| Item precision | 263/265 (99%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 256/256 (100%) | ≥ 95% |
| Quantity exact | 256/256 (100%) | ≥ 95% |
| Intent accuracy | 259/264 (98%) | report |
| Asks: same kinds as the labels (messages with text) | 273/281 (97%) | report |
| Outcome agreement (matched items) | 262/263 (100%) | report |
| Escalation rate (extracted items) | 54/284 (19%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.2317 for 300 messages (300 LLM calls), $0.411 per 100 messages | report |
| Latency (seconds per LLM call) | median 5.6 s, max 28.1 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 231, max 2123 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 256/256 (100%) | ≥ 90% |
| model | 255/256 (100%) | ≥ 90% |
| cpu_tier | 256/256 (100%) | ≥ 90% |
| cpu_gen | 256/256 (100%) | ≥ 90% |
| ram_gb | 256/256 (100%) | ≥ 90% |
| storage_gb | 256/256 (100%) | ≥ 90% |
| screen_in | 255/256 (100%) | ≥ 90% |
| condition | 256/256 (100%) | ≥ 90% |
| device_type | 254/256 (99%) | report |
| ram_type | 256/256 (100%) | report |
| storage_type | 251/256 (98%) | report |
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
| details_answer | 10/10 (100%) |
| new_offer | 165/165 (100%) |
| other | 54/58 (93%) |
| price_revision | 2/2 (100%) |
| question | 24/25 (96%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 8/10 (80%) | 8/9 (89%) |
| our_price | 11/11 (100%) | 11/12 (92%) |
| payment_pickup_po | 10/12 (83%) | 10/10 (100%) |
| quantity_needed | 2/5 (40%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/3 (67%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 44 |  |  |  |
| incomplete |  | 152 |  | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 65 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | storage_type: wrong | 4 | 6fa04418dc | | |
| 2 | ask quantity_needed: missed | 3 | 42183fab00 | | |
| 3 | intent other read as details_answer | 2 | 7deef4ba87 | | |
| 4 | not an offer, read as one | 2 | 7deef4ba87 | | |
| 5 | item extra | 2 | 7deef4ba87 | | |
| 6 | intent other read as question | 2 | 7385e4ccc3 | | |
| 7 | ask payment_pickup_po: missed | 2 | 230a533fac | | |
| 8 | ask other: missed | 2 | 32fe9e4cbd | | |
| 9 | device_type: missed | 2 | 7a33f741ac | | |
| 10 | storage_type: filled in, not stated | 1 | 1d7b540e1d | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 284
- items escalated: 54
- intents: 264
- intents right: 259
- asks messages: 281
- asks exact: 273
- gold offers: 173
- extracted offers: 175
- offers found: 173
- gold items: 264
- extracted items: 265
- matched items: 263
- price exact: 256
- unclear items (fields not scored): 7
- unclear (not scored): 19
- revisions (items not scored): 2
