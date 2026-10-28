# Extraction eval: dev_sol_low_v16

Run 28 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v16`, pipeline `0.30.0`, config `1d6a8021757c`, pricing sheet `56cd5a358696`, demand `2026-10-28T0805Z_b83dd8182aba.json (b83dd8182aba)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v16_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/187 (97%) | report |
| Item recall | 272/272 (100%) | ≥ 95% |
| Item precision | 272/278 (98%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 264/265 (100%) | ≥ 95% |
| Quantity exact | 265/265 (100%) | ≥ 95% |
| Intent accuracy | 267/285 (94%) | report |
| Asks: same kinds as the labels (messages with text) | 295/302 (98%) | report |
| Outcome agreement (matched items) | 272/272 (100%) | report |
| Escalation rate (extracted items) | 73/315 (23%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.7701 for 329 messages (329 LLM calls), $0.538 per 100 messages | report |
| Latency (seconds per LLM call) | median 3.6 s, max 18.7 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 250, max 2391 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 264/265 (100%) | ≥ 90% |
| model | 264/265 (100%) | ≥ 90% |
| cpu_tier | 265/265 (100%) | ≥ 90% |
| cpu_gen | 264/265 (100%) | ≥ 90% |
| ram_gb | 265/265 (100%) | ≥ 90% |
| storage_gb | 265/265 (100%) | ≥ 90% |
| screen_in | 265/265 (100%) | ≥ 90% |
| condition | 263/265 (99%) | ≥ 90% |
| device_type | 261/265 (98%) | report |
| ram_type | 265/265 (100%) | report |
| storage_type | 265/265 (100%) | report |
| touch | 265/265 (100%) | report |
| gpu | 265/265 (100%) | report |
| working | 264/265 (100%) | report |
| gst_terms | 265/265 (100%) | report |
| qty | 265/265 (100%) | ≥ 95% |
| price | 264/265 (100%) | ≥ 95% |
| price_kind | 265/265 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/1 (100%) |
| decline | 0/3 (0%) |
| details_answer | 16/17 (94%) |
| new_offer | 166/166 (100%) |
| other | 56/66 (85%) |
| price_revision | 2/4 (50%) |
| question | 26/28 (93%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/3 (0%) |
| other | 10/11 (91%) | 10/11 (91%) |
| our_price | 11/12 (92%) | 11/11 (100%) |
| payment_pickup_po | 11/12 (92%) | 11/13 (85%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 53 |  |  |  |
| incomplete |  | 198 |  |  |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 20 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | intent other read as details_answer | 6 | 8b94d5af9d | | |
| 2 | not an offer, read as one | 6 | 8b94d5af9d | | |
| 3 | item extra | 6 | 8b94d5af9d | | |
| 4 | device_type: filled in, not stated | 4 | cf2f94f78e | | |
| 5 | intent decline read as question | 3 | 0d73cdc446 | | |
| 6 | ask best_price: extra | 3 | 0d73cdc446 | | |
| 7 | condition: missed | 2 | 0282b8f98d | | |
| 8 | intent other read as question | 2 | 4a16944848 | | |
| 9 | ask payment_pickup_po: extra | 2 | 230a533fac | | |
| 10 | working: filled in, not stated | 1 | 3e4e225ba9 | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 315
- items escalated: 73
- intents: 285
- intents right: 267
- asks messages: 302
- asks exact: 295
- gold offers: 181
- extracted offers: 187
- offers found: 181
- gold items: 272
- extracted items: 278
- matched items: 272
- price exact: 264
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
