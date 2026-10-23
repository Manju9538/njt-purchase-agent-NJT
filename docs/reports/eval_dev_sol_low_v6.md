# Extraction eval: dev_sol_low_v6

Run 20 Oct 2026 by `eval/run_eval.py`, split `dev`: 300 labelled messages (284 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v6`, pipeline `0.10.0`, config `240dd1c7b2cd`, pricing sheet `56cd5a358696`, demand `2026-10-18T1516Z_123bccd6018f.json (123bccd6018f)`, labels `58bd73ad1f09`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v6_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 176/176 (100%) | ≥ 95% |
| Offer detection precision | 176/179 (98%) | report |
| Item recall | 261/263 (99%) | ≥ 95% |
| Item precision | 261/270 (97%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 252/252 (100%) | ≥ 95% |
| Quantity exact | 252/252 (100%) | ≥ 95% |
| Intent accuracy | 254/267 (95%) | report |
| Asks: same kinds as the labels (messages with text) | 281/284 (99%) | report |
| Outcome agreement (matched items) | 258/261 (99%) | report |
| Escalation rate (extracted items) | 58/288 (20%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.2257 for 300 messages (300 LLM calls), $0.409 per 100 messages | report |
| Latency (seconds per LLM call) | median 5.5 s, max 29.5 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 232, max 2090 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 252/252 (100%) | ≥ 90% |
| model | 226/252 (90%) | ≥ 90% |
| cpu_tier | 251/252 (100%) | ≥ 90% |
| cpu_gen | 252/252 (100%) | ≥ 90% |
| ram_gb | 251/252 (100%) | ≥ 90% |
| storage_gb | 251/252 (100%) | ≥ 90% |
| screen_in | 250/252 (99%) | ≥ 90% |
| condition | 252/252 (100%) | ≥ 90% |
| device_type | 249/252 (99%) | report |
| ram_type | 252/252 (100%) | report |
| storage_type | 249/252 (99%) | report |
| touch | 252/252 (100%) | report |
| gpu | 249/252 (99%) | report |
| working | 252/252 (100%) | report |
| gst_terms | 252/252 (100%) | report |
| qty | 252/252 (100%) | ≥ 95% |
| price | 252/252 (100%) | ≥ 95% |
| price_kind | 252/252 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/2 (50%) |
| decline | 3/3 (100%) |
| details_answer | 9/12 (75%) |
| new_offer | 164/166 (99%) |
| other | 55/59 (93%) |
| price_revision | 1/1 (100%) |
| question | 21/24 (88%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| other | 9/10 (90%) | 9/10 (90%) |
| our_price | 11/11 (100%) | 11/11 (100%) |
| payment_pickup_po | 12/12 (100%) | 12/12 (100%) |
| quantity_needed | 4/5 (80%) | 4/4 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 44 |  |  |  |
| incomplete |  | 151 | 2 | 1 |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 62 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | model: wrong | 25 | 06d6d920c2 | | |
| 2 | item extra | 9 | 7deef4ba87 | | |
| 3 | storage_type: filled in, not stated | 3 | 1d7b540e1d | | |
| 4 | intent other read as details_answer | 3 | 7deef4ba87 | | |
| 5 | not an offer, read as one | 3 | 7deef4ba87 | | |
| 6 | intent question read as other | 3 | 1eefe05e1a | | |
| 7 | device_type: filled in, not stated | 3 | 6bed6f1359 | | |
| 8 | item missed | 2 | be4cb89ac4 | | |
| 9 | gpu: filled in, not stated | 2 | 4681ed1a1d | | |
| 10 | intent details_answer read as price_revision | 2 | 07f4cb0d16 | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 288
- items escalated: 58
- intents: 267
- intents right: 254
- asks messages: 284
- asks exact: 281
- gold offers: 176
- extracted offers: 179
- offers found: 176
- gold items: 263
- extracted items: 270
- matched items: 261
- price exact: 252
- unclear items (fields not scored): 9
- unclear (not scored): 16
- revisions (items not scored): 1
