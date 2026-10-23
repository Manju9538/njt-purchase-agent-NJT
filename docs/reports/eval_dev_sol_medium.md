# Extraction eval: dev_sol_medium

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6.1-sol`, effort `medium`, prompt `extract_v5`, pipeline `0.9.0`, config `acc0b1f73d49`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_medium_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 175/175 (100%) | ≥ 95% |
| Offer detection precision | 175/197 (89%) | report |
| Item recall | 255/255 (100%) | ≥ 95% |
| Item precision | 255/294 (87%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 232/245 (95%) | ≥ 95% |
| Quantity exact | 241/245 (98%) | ≥ 95% |
| Intent accuracy | 239/270 (89%) | report |
| Asks: same kinds as the labels (messages with text) | 272/287 (95%) | report |
| Outcome agreement (matched items) | 235/255 (92%) | report |
| Escalation rate (extracted items) | 72/309 (23%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.4983 for 300 messages (300 LLM calls), $0.499 per 100 messages | report |
| Latency (seconds per LLM call) | median 6.5 s, max 36.5 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 290, max 2340 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 235/245 (96%) | ≥ 90% |
| model | 196/245 (80%) | ≥ 90% |
| cpu_tier | 243/245 (99%) | ≥ 90% |
| cpu_gen | 239/245 (98%) | ≥ 90% |
| ram_gb | 243/245 (99%) | ≥ 90% |
| storage_gb | 244/245 (100%) | ≥ 90% |
| screen_in | 243/245 (99%) | ≥ 90% |
| condition | 245/245 (100%) | ≥ 90% |
| device_type | 243/245 (99%) | report |
| ram_type | 243/245 (99%) | report |
| storage_type | 244/245 (100%) | report |
| touch | 245/245 (100%) | report |
| gpu | 240/245 (98%) | report |
| working | 245/245 (100%) | report |
| gst_terms | 245/245 (100%) | report |
| qty | 241/245 (98%) | ≥ 95% |
| price | 232/245 (95%) | ≥ 95% |
| price_kind | 245/245 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/2 (50%) |
| decline | 3/3 (100%) |
| details_answer | 10/14 (71%) |
| new_offer | 165/166 (99%) |
| other | 40/64 (62%) |
| price_revision | 1/1 (100%) |
| question | 19/20 (95%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 4/5 (80%) | 4/11 (36%) |
| our_price | 10/10 (100%) | 10/11 (91%) |
| payment_pickup_po | 10/10 (100%) | 10/13 (77%) |
| quantity_needed | 2/2 (100%) | 2/5 (40%) |
| requirements | 1/1 (100%) | 1/2 (50%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 43 |  |  |  |
| incomplete | 2 | 136 | 10 | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  | 4 | 3 | 55 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 48 | 06d6d920c2 | | |
| 2 | item extra | 39 | 8b94d5af9d | | |
| 3 | not an offer, read as one | 22 | 8b94d5af9d | | |
| 4 | intent other read as new_offer | 12 | 8b94d5af9d | | |
| 5 | price: filled in, not stated | 11 | 643855e301 | | |
| 6 | brand: missed | 10 | 9a3e65f6a7 | | |
| 7 | ask other: extra | 7 | ee18262521 | | |
| 8 | cpu_gen: filled in, not stated | 6 | 6817ffb821 | | |
| 9 | qty: filled in, not stated | 4 | 013013cb8c | | |
| 10 | intent other read as details_answer | 4 | 4b00ec7584 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 309
- items escalated: 72
- intents: 270
- intents right: 239
- asks messages: 287
- asks exact: 272
- gold offers: 175
- extracted offers: 197
- offers found: 175
- gold items: 255
- extracted items: 294
- matched items: 255
- price exact: 232
- unclear items (fields not scored): 10
- unclear (not scored): 13
