# Extraction eval: dev_sol_low_v13

Run 27 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v13`, pipeline `0.25.0`, config `5f09c0511479`, pricing sheet `56cd5a358696`, demand `2026-10-26T1839Z_db5af2d1d06f.json (db5af2d1d06f)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v13_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/188 (96%) | report |
| Item recall | 272/272 (100%) | ≥ 95% |
| Item precision | 272/280 (97%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 264/265 (100%) | ≥ 95% |
| Quantity exact | 265/265 (100%) | ≥ 95% |
| Intent accuracy | 268/285 (94%) | report |
| Asks: same kinds as the labels (messages with text) | 297/302 (98%) | report |
| Outcome agreement (matched items) | 272/272 (100%) | report |
| Escalation rate (extracted items) | 67/318 (21%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.7613 for 329 messages (329 LLM calls), $0.535 per 100 messages | report |
| Latency (seconds per LLM call) | median 4.0 s, max 22.7 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 244, max 2352 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 263/265 (99%) | ≥ 90% |
| model | 263/265 (99%) | ≥ 90% |
| cpu_tier | 265/265 (100%) | ≥ 90% |
| cpu_gen | 265/265 (100%) | ≥ 90% |
| ram_gb | 265/265 (100%) | ≥ 90% |
| storage_gb | 265/265 (100%) | ≥ 90% |
| screen_in | 265/265 (100%) | ≥ 90% |
| condition | 263/265 (99%) | ≥ 90% |
| device_type | 262/265 (99%) | report |
| ram_type | 265/265 (100%) | report |
| storage_type | 265/265 (100%) | report |
| touch | 265/265 (100%) | report |
| gpu | 265/265 (100%) | report |
| working | 265/265 (100%) | report |
| gst_terms | 264/265 (100%) | report |
| qty | 265/265 (100%) | ≥ 95% |
| price | 264/265 (100%) | ≥ 95% |
| price_kind | 265/265 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/1 (100%) |
| decline | 0/3 (0%) |
| details_answer | 17/17 (100%) |
| new_offer | 166/166 (100%) |
| other | 54/66 (82%) |
| price_revision | 2/4 (50%) |
| question | 28/28 (100%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/3 (0%) |
| other | 11/11 (100%) | 11/11 (100%) |
| our_price | 12/12 (100%) | 12/12 (100%) |
| payment_pickup_po | 11/12 (92%) | 11/12 (92%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 45 |  |  |  |
| incomplete |  | 127 |  |  |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 99 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | item extra | 8 | 8b94d5af9d | | |
| 2 | not an offer, read as one | 7 | 8b94d5af9d | | |
| 3 | intent other read as details_answer | 6 | 8b94d5af9d | | |
| 4 | intent other read as question | 4 | 4a16944848 | | |
| 5 | intent decline read as question | 3 | 0d73cdc446 | | |
| 6 | ask best_price: extra | 3 | 0d73cdc446 | | |
| 7 | model: wrong | 2 | be4cb89ac4 | | |
| 8 | condition: filled in, not stated | 2 | f8bb148365 | | |
| 9 | brand: filled in, not stated | 2 | cc07e13085 | | |
| 10 | device_type: missed | 2 | 7a33f741ac | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 318
- items escalated: 67
- intents: 285
- intents right: 268
- asks messages: 302
- asks exact: 297
- gold offers: 181
- extracted offers: 188
- offers found: 181
- gold items: 272
- extracted items: 280
- matched items: 272
- price exact: 264
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
