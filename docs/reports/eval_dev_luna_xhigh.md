# Extraction eval: dev_luna_xhigh

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6-luna`, effort `xhigh`, prompt `extract_v5`, pipeline `0.9.0`, config `89647417dbc4`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_luna_xhigh_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 174/175 (99%) | ≥ 95% |
| Offer detection precision | 174/193 (90%) | report |
| Item recall | 246/255 (96%) | ≥ 95% |
| Item precision | 246/271 (91%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 224/237 (95%) | ≥ 95% |
| Quantity exact | 234/237 (99%) | ≥ 95% |
| Intent accuracy | 238/270 (88%) | report |
| Asks: same kinds as the labels (messages with text) | 274/287 (95%) | report |
| Outcome agreement (matched items) | 224/246 (91%) | report |
| Escalation rate (extracted items) | 72/285 (25%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $0.1817 for 300 messages (295 LLM calls), $0.061 per 100 messages | report |
| Latency (seconds per LLM call) | median 10.4 s, max 48.9 s (295 of 295 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 924, max 3984 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 232/237 (98%) | ≥ 90% |
| model | 179/237 (76%) | ≥ 90% |
| cpu_tier | 237/237 (100%) | ≥ 90% |
| cpu_gen | 237/237 (100%) | ≥ 90% |
| ram_gb | 237/237 (100%) | ≥ 90% |
| storage_gb | 236/237 (100%) | ≥ 90% |
| screen_in | 237/237 (100%) | ≥ 90% |
| condition | 235/237 (99%) | ≥ 90% |
| device_type | 218/237 (92%) | report |
| ram_type | 237/237 (100%) | report |
| storage_type | 229/237 (97%) | report |
| touch | 237/237 (100%) | report |
| gpu | 231/237 (97%) | report |
| working | 237/237 (100%) | report |
| gst_terms | 237/237 (100%) | report |
| qty | 234/237 (99%) | ≥ 95% |
| price | 224/237 (95%) | ≥ 95% |
| price_kind | 237/237 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/2 (50%) |
| decline | 3/3 (100%) |
| details_answer | 11/14 (79%) |
| new_offer | 164/166 (99%) |
| other | 42/64 (66%) |
| price_revision | 0/1 (0%) |
| question | 17/20 (85%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 3/5 (60%) | 3/8 (38%) |
| our_price | 10/10 (100%) | 10/14 (71%) |
| payment_pickup_po | 9/10 (90%) | 9/9 (100%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 0/1 (0%) | 0/1 (0%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 43 |  |  |  |
| incomplete |  | 124 | 15 | 4 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  | 3 | 56 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 58 | 06d6d920c2 | | |
| 2 | item extra | 25 | 8b94d5af9d | | |
| 3 | device_type: filled in, not stated | 19 | ba9c279d2a | | |
| 4 | not an offer, read as one | 19 | 8b94d5af9d | | |
| 5 | intent other read as new_offer | 13 | 8b94d5af9d | | |
| 6 | price: filled in, not stated | 11 | 643855e301 | | |
| 7 | item missed | 9 | be4cb89ac4 | | |
| 8 | extraction failed | 5 | be4cb89ac4 | | |
| 9 | ask other: extra | 5 | ee18262521 | | |
| 10 | storage_type: missed | 5 | cc07e13085 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 285
- items escalated: 72
- intents: 270
- intents right: 238
- asks messages: 287
- asks exact: 274
- gold offers: 175
- extracted offers: 193
- offers found: 174
- gold items: 255
- extracted items: 271
- matched items: 246
- price exact: 224
- unclear items (fields not scored): 9
- unclear (not scored): 13
