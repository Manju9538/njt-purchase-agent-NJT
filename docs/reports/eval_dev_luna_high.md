# Extraction eval: dev_luna_high

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6-luna`, effort `high`, prompt `extract_v5`, pipeline `0.9.0`, config `2c421bdebec4`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_luna_high_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 174/175 (99%) | ≥ 95% |
| Offer detection precision | 174/195 (89%) | report |
| Item recall | 253/255 (99%) | ≥ 95% |
| Item precision | 253/283 (89%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 232/245 (95%) | ≥ 95% |
| Quantity exact | 242/245 (99%) | ≥ 95% |
| Intent accuracy | 243/270 (90%) | report |
| Asks: same kinds as the labels (messages with text) | 271/287 (94%) | report |
| Outcome agreement (matched items) | 231/253 (91%) | report |
| Escalation rate (extracted items) | 69/297 (23%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $0.1451 for 300 messages (300 LLM calls), $0.048 per 100 messages | report |
| Latency (seconds per LLM call) | median 9.6 s, max 215.7 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 684, max 3680 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 237/245 (97%) | ≥ 90% |
| model | 184/245 (75%) | ≥ 90% |
| cpu_tier | 245/245 (100%) | ≥ 90% |
| cpu_gen | 244/245 (100%) | ≥ 90% |
| ram_gb | 244/245 (100%) | ≥ 90% |
| storage_gb | 244/245 (100%) | ≥ 90% |
| screen_in | 245/245 (100%) | ≥ 90% |
| condition | 241/245 (98%) | ≥ 90% |
| device_type | 228/245 (93%) | report |
| ram_type | 243/245 (99%) | report |
| storage_type | 237/245 (97%) | report |
| touch | 245/245 (100%) | report |
| gpu | 239/245 (98%) | report |
| working | 245/245 (100%) | report |
| gst_terms | 245/245 (100%) | report |
| qty | 242/245 (99%) | ≥ 95% |
| price | 232/245 (95%) | ≥ 95% |
| price_kind | 245/245 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/2 (50%) |
| decline | 3/3 (100%) |
| details_answer | 12/14 (86%) |
| new_offer | 165/166 (99%) |
| other | 44/64 (69%) |
| price_revision | 1/1 (100%) |
| question | 17/20 (85%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 3/5 (60%) | 3/9 (33%) |
| our_price | 10/10 (100%) | 10/13 (77%) |
| payment_pickup_po | 8/10 (80%) | 8/8 (100%) |
| quantity_needed | 2/2 (100%) | 2/4 (50%) |
| requirements | 0/1 (0%) | 0/1 (0%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 43 |  |  |  |
| incomplete | 1 | 131 | 10 | 5 |
| needs_human |  |  | 1 |  |
| not_in_demand |  | 4 | 2 | 56 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 61 | 06d6d920c2 | | |
| 2 | item extra | 30 | 8b94d5af9d | | |
| 3 | not an offer, read as one | 21 | 8b94d5af9d | | |
| 4 | device_type: filled in, not stated | 16 | 3e4e225ba9 | | |
| 5 | intent other read as new_offer | 12 | 8b94d5af9d | | |
| 6 | price: filled in, not stated | 11 | 643855e301 | | |
| 7 | brand: missed | 8 | 9a3e65f6a7 | | |
| 8 | ask other: extra | 6 | ee18262521 | | |
| 9 | storage_type: missed | 5 | cc07e13085 | | |
| 10 | gpu: wrong | 4 | 42183fab00 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 297
- items escalated: 69
- intents: 270
- intents right: 243
- asks messages: 287
- asks exact: 271
- gold offers: 175
- extracted offers: 195
- offers found: 174
- gold items: 255
- extracted items: 283
- matched items: 253
- price exact: 232
- unclear items (fields not scored): 8
- unclear (not scored): 13
