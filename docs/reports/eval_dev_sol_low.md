# Extraction eval: dev_sol_low

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (287 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v5`, pipeline `0.9.0`, config `079fdbfe58f9`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `ebe1456ba8db`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 175/175 (100%) | ≥ 95% |
| Offer detection precision | 175/196 (89%) | report |
| Item recall | 255/255 (100%) | ≥ 95% |
| Item precision | 255/292 (87%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 233/245 (95%) | ≥ 95% |
| Quantity exact | 238/245 (97%) | ≥ 95% |
| Intent accuracy | 243/270 (90%) | report |
| Asks: same kinds as the labels (messages with text) | 273/287 (95%) | report |
| Outcome agreement (matched items) | 242/255 (95%) | report |
| Escalation rate (extracted items) | 71/307 (23%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.2085 for 300 messages (300 LLM calls), $0.403 per 100 messages | report |
| Latency (seconds per LLM call) | median 5.1 s, max 27.6 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 224, max 2019 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 234/245 (96%) | ≥ 90% |
| model | 196/245 (80%) | ≥ 90% |
| cpu_tier | 244/245 (100%) | ≥ 90% |
| cpu_gen | 239/245 (98%) | ≥ 90% |
| ram_gb | 238/245 (97%) | ≥ 90% |
| storage_gb | 244/245 (100%) | ≥ 90% |
| screen_in | 244/245 (100%) | ≥ 90% |
| condition | 245/245 (100%) | ≥ 90% |
| device_type | 244/245 (100%) | report |
| ram_type | 243/245 (99%) | report |
| storage_type | 243/245 (99%) | report |
| touch | 245/245 (100%) | report |
| gpu | 241/245 (98%) | report |
| working | 245/245 (100%) | report |
| gst_terms | 245/245 (100%) | report |
| qty | 238/245 (97%) | ≥ 95% |
| price | 233/245 (95%) | ≥ 95% |
| price_kind | 245/245 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/2 (50%) |
| decline | 3/3 (100%) |
| details_answer | 12/14 (86%) |
| new_offer | 166/166 (100%) |
| other | 42/64 (66%) |
| price_revision | 1/1 (100%) |
| question | 18/20 (90%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 4/5 (80%) | 4/11 (36%) |
| our_price | 10/10 (100%) | 10/11 (91%) |
| payment_pickup_po | 10/10 (100%) | 10/12 (83%) |
| quantity_needed | 2/2 (100%) | 2/5 (40%) |
| requirements | 1/1 (100%) | 1/2 (50%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 43 |  |  |  |
| incomplete | 2 | 138 | 8 | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  | 2 | 60 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 49 | 06d6d920c2 | | |
| 2 | item extra | 37 | 8b94d5af9d | | |
| 3 | not an offer, read as one | 21 | 8b94d5af9d | | |
| 4 | intent other read as new_offer | 10 | 8b94d5af9d | | |
| 5 | brand: missed | 10 | 9a3e65f6a7 | | |
| 6 | price: filled in, not stated | 10 | 7f90253a2c | | |
| 7 | ram_gb: filled in, not stated | 7 | 4227cbae69 | | |
| 8 | ask other: extra | 7 | ee18262521 | | |
| 9 | cpu_gen: filled in, not stated | 6 | 6817ffb821 | | |
| 10 | intent other read as details_answer | 4 | 7deef4ba87 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 307
- items escalated: 71
- intents: 270
- intents right: 243
- asks messages: 287
- asks exact: 273
- gold offers: 175
- extracted offers: 196
- offers found: 175
- gold items: 255
- extracted items: 292
- matched items: 255
- price exact: 233
- unclear items (fields not scored): 10
- unclear (not scored): 13
