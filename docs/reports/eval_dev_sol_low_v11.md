# Extraction eval: dev_sol_low_v11

Run 26 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v11`, pipeline `0.22.0`, config `9faa2d14d116`, pricing sheet `56cd5a358696`, demand `2026-10-26T1228Z_f660204ea869.json (f660204ea869)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v11_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/186 (97%) | report |
| Item recall | 272/272 (100%) | ≥ 95% |
| Item precision | 272/278 (98%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 264/265 (100%) | ≥ 95% |
| Quantity exact | 265/265 (100%) | ≥ 95% |
| Intent accuracy | 271/285 (95%) | report |
| Asks: same kinds as the labels (messages with text) | 296/302 (98%) | report |
| Outcome agreement (matched items) | 271/272 (100%) | report |
| Escalation rate (extracted items) | 64/312 (21%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.6918 for 329 messages (329 LLM calls), $0.514 per 100 messages | report |
| Latency (seconds per LLM call) | median 4.2 s, max 37.8 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 229, max 2154 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 264/265 (100%) | ≥ 90% |
| model | 263/265 (99%) | ≥ 90% |
| cpu_tier | 265/265 (100%) | ≥ 90% |
| cpu_gen | 264/265 (100%) | ≥ 90% |
| ram_gb | 265/265 (100%) | ≥ 90% |
| storage_gb | 265/265 (100%) | ≥ 90% |
| screen_in | 265/265 (100%) | ≥ 90% |
| condition | 265/265 (100%) | ≥ 90% |
| device_type | 261/265 (98%) | report |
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
| details_answer | 16/17 (94%) |
| new_offer | 166/166 (100%) |
| other | 57/66 (86%) |
| price_revision | 3/4 (75%) |
| question | 28/28 (100%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/3 (0%) |
| other | 10/11 (91%) | 10/10 (100%) |
| our_price | 12/12 (100%) | 12/12 (100%) |
| payment_pickup_po | 11/12 (92%) | 11/13 (85%) |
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
| 1 | intent other read as details_answer | 6 | 4b00ec7584 | | |
| 2 | item extra | 6 | 4b00ec7584 | | |
| 3 | not an offer, read as one | 5 | 4b00ec7584 | | |
| 4 | intent decline read as question | 3 | 0d73cdc446 | | |
| 5 | ask best_price: extra | 3 | 0d73cdc446 | | |
| 6 | model: wrong | 2 | be4cb89ac4 | | |
| 7 | intent other read as question | 2 | 4a16944848 | | |
| 8 | ask payment_pickup_po: extra | 2 | bc93d9ab97 | | |
| 9 | device_type: missed | 2 | 7a33f741ac | | |
| 10 | device_type: filled in, not stated | 2 | 9961a7c5c7 | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 312
- items escalated: 64
- intents: 285
- intents right: 271
- asks messages: 302
- asks exact: 296
- gold offers: 181
- extracted offers: 186
- offers found: 181
- gold items: 272
- extracted items: 278
- matched items: 272
- price exact: 264
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
