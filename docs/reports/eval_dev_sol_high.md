# Extraction eval: dev_sol_high

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6.1-sol`, effort `high`, prompt `extract_v5`, pipeline `0.9.0`, config `e47127e554e7`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_high_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 175/175 (100%) | ≥ 95% |
| Offer detection precision | 175/197 (89%) | report |
| Item recall | 255/255 (100%) | ≥ 95% |
| Item precision | 255/293 (87%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 232/245 (95%) | ≥ 95% |
| Quantity exact | 241/245 (98%) | ≥ 95% |
| Intent accuracy | 243/270 (90%) | report |
| Asks: same kinds as the labels (messages with text) | 270/287 (94%) | report |
| Outcome agreement (matched items) | 239/255 (94%) | report |
| Escalation rate (extracted items) | 68/308 (22%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $2.3010 for 300 messages (300 LLM calls), $0.767 per 100 messages | report |
| Latency (seconds per LLM call) | median 11.5 s, max 54.8 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 586, max 3768 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 234/245 (96%) | ≥ 90% |
| model | 192/245 (78%) | ≥ 90% |
| cpu_tier | 245/245 (100%) | ≥ 90% |
| cpu_gen | 239/245 (98%) | ≥ 90% |
| ram_gb | 238/245 (97%) | ≥ 90% |
| storage_gb | 244/245 (100%) | ≥ 90% |
| screen_in | 245/245 (100%) | ≥ 90% |
| condition | 245/245 (100%) | ≥ 90% |
| device_type | 244/245 (100%) | report |
| ram_type | 245/245 (100%) | report |
| storage_type | 243/245 (99%) | report |
| touch | 245/245 (100%) | report |
| gpu | 241/245 (98%) | report |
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
| details_answer | 12/14 (86%) |
| new_offer | 166/166 (100%) |
| other | 41/64 (64%) |
| price_revision | 1/1 (100%) |
| question | 19/20 (95%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 4/5 (80%) | 4/12 (33%) |
| our_price | 10/10 (100%) | 10/11 (91%) |
| payment_pickup_po | 10/10 (100%) | 10/13 (77%) |
| quantity_needed | 2/2 (100%) | 2/5 (40%) |
| requirements | 1/1 (100%) | 1/3 (33%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 43 |  |  |  |
| incomplete | 1 | 139 | 8 | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  | 4 | 2 | 56 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 53 | 06d6d920c2 | | |
| 2 | item extra | 38 | 8b94d5af9d | | |
| 3 | not an offer, read as one | 22 | 8b94d5af9d | | |
| 4 | intent other read as new_offer | 12 | 8b94d5af9d | | |
| 5 | price: filled in, not stated | 11 | 643855e301 | | |
| 6 | brand: missed | 10 | 9a3e65f6a7 | | |
| 7 | ask other: extra | 8 | a40c23cbfe | | |
| 8 | ram_gb: filled in, not stated | 7 | 4227cbae69 | | |
| 9 | cpu_gen: filled in, not stated | 6 | 6817ffb821 | | |
| 10 | intent other read as question | 5 | 32fe9e4cbd | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 308
- items escalated: 68
- intents: 270
- intents right: 243
- asks messages: 287
- asks exact: 270
- gold offers: 175
- extracted offers: 197
- offers found: 175
- gold items: 255
- extracted items: 293
- matched items: 255
- price exact: 232
- unclear items (fields not scored): 10
- unclear (not scored): 13
