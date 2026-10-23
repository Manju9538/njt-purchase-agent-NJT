# Extraction eval: dev_luna_medium

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6-luna`, effort `medium`, prompt `extract_v5`, pipeline `0.9.0`, config `0fd0683d83de`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_luna_medium_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 174/175 (99%) | ≥ 95% |
| Offer detection precision | 174/194 (90%) | report |
| Item recall | 253/255 (99%) | ≥ 95% |
| Item precision | 253/284 (89%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 232/245 (95%) | ≥ 95% |
| Quantity exact | 242/245 (99%) | ≥ 95% |
| Intent accuracy | 243/270 (90%) | report |
| Asks: same kinds as the labels (messages with text) | 273/287 (95%) | report |
| Outcome agreement (matched items) | 229/253 (91%) | report |
| Escalation rate (extracted items) | 70/296 (24%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $0.1068 for 300 messages (300 LLM calls), $0.036 per 100 messages | report |
| Latency (seconds per LLM call) | median 7.0 s, max 29.5 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 494, max 2686 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 242/245 (99%) | ≥ 90% |
| model | 183/245 (75%) | ≥ 90% |
| cpu_tier | 245/245 (100%) | ≥ 90% |
| cpu_gen | 236/245 (96%) | ≥ 90% |
| ram_gb | 244/245 (100%) | ≥ 90% |
| storage_gb | 244/245 (100%) | ≥ 90% |
| screen_in | 245/245 (100%) | ≥ 90% |
| condition | 239/245 (98%) | ≥ 90% |
| device_type | 221/245 (90%) | report |
| ram_type | 245/245 (100%) | report |
| storage_type | 239/245 (98%) | report |
| touch | 245/245 (100%) | report |
| gpu | 240/245 (98%) | report |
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
| other | 45/64 (70%) |
| price_revision | 0/1 (0%) |
| question | 17/20 (85%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/1 (0%) |
| other | 3/5 (60%) | 3/8 (38%) |
| our_price | 10/10 (100%) | 10/12 (83%) |
| payment_pickup_po | 10/10 (100%) | 10/11 (91%) |
| quantity_needed | 2/2 (100%) | 2/4 (50%) |
| requirements | 0/1 (0%) | 0/1 (0%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 42 |  |  |  |
| incomplete | 3 | 127 | 12 | 6 |
| needs_human |  |  | 1 |  |
| not_in_demand | 1 |  | 2 | 59 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 62 | 06d6d920c2 | | |
| 2 | item extra | 31 | 8b94d5af9d | | |
| 3 | device_type: filled in, not stated | 23 | ba9c279d2a | | |
| 4 | not an offer, read as one | 20 | 8b94d5af9d | | |
| 5 | price: filled in, not stated | 11 | 643855e301 | | |
| 6 | intent other read as new_offer | 9 | 8b94d5af9d | | |
| 7 | cpu_gen: filled in, not stated | 9 | 5c975b63fd | | |
| 8 | condition: missed | 6 | 0282b8f98d | | |
| 9 | ask other: extra | 5 | ee18262521 | | |
| 10 | storage_type: missed | 5 | cc07e13085 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 296
- items escalated: 70
- intents: 270
- intents right: 243
- asks messages: 287
- asks exact: 273
- gold offers: 175
- extracted offers: 194
- offers found: 174
- gold items: 255
- extracted items: 284
- matched items: 253
- price exact: 232
- unclear items (fields not scored): 8
- unclear (not scored): 13
