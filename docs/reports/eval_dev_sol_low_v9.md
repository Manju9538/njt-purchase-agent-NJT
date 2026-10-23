# Extraction eval: dev_sol_low_v9

Run 23 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v9`, pipeline `0.12.0`, config `ef3afe9f6101`, pricing sheet `56cd5a358696`, demand `2026-10-22T0552Z_08766e17976d.json (08766e17976d)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v9_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/186 (97%) | report |
| Item recall | 272/272 (100%) | ≥ 95% |
| Item precision | 272/277 (98%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 264/265 (100%) | ≥ 95% |
| Quantity exact | 265/265 (100%) | ≥ 95% |
| Intent accuracy | 278/285 (98%) | report |
| Asks: same kinds as the labels (messages with text) | 300/302 (99%) | report |
| Outcome agreement (matched items) | 271/272 (100%) | report |
| Escalation rate (extracted items) | 62/311 (20%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.3338 for 329 messages (329 LLM calls), $0.405 per 100 messages | report |
| Latency (seconds per LLM call) | median 6.3 s, max 30.7 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 231, max 2161 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 265/265 (100%) | ≥ 90% |
| model | 265/265 (100%) | ≥ 90% |
| cpu_tier | 265/265 (100%) | ≥ 90% |
| cpu_gen | 265/265 (100%) | ≥ 90% |
| ram_gb | 265/265 (100%) | ≥ 90% |
| storage_gb | 265/265 (100%) | ≥ 90% |
| screen_in | 264/265 (100%) | ≥ 90% |
| condition | 265/265 (100%) | ≥ 90% |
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
| decline | 3/3 (100%) |
| details_answer | 17/17 (100%) |
| new_offer | 166/166 (100%) |
| other | 61/66 (92%) |
| price_revision | 3/4 (75%) |
| question | 27/28 (96%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 10/11 (91%) | 10/10 (100%) |
| our_price | 12/12 (100%) | 12/12 (100%) |
| payment_pickup_po | 12/12 (100%) | 12/14 (86%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 45 |  |  |  |
| incomplete |  | 157 |  | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 68 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | intent other read as details_answer | 5 | 8b94d5af9d | | |
| 2 | not an offer, read as one | 5 | 8b94d5af9d | | |
| 3 | item extra | 5 | 8b94d5af9d | | |
| 4 | ask payment_pickup_po: extra | 2 | bc93d9ab97 | | |
| 5 | device_type: missed | 2 | 7a33f741ac | | |
| 6 | screen_in: missed | 1 | 58831eea49 | | |
| 7 | intent question read as other | 1 | 7385e4ccc3 | | |
| 8 | ask other: missed | 1 | bc93d9ab97 | | |
| 9 | intent price_revision read as other | 1 | 3dbd6293e5 | | |
| 10 | gst_terms: missed | 1 | a040951fd3 | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 311
- items escalated: 62
- intents: 285
- intents right: 278
- asks messages: 302
- asks exact: 300
- gold offers: 181
- extracted offers: 186
- offers found: 181
- gold items: 272
- extracted items: 277
- matched items: 272
- price exact: 264
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
