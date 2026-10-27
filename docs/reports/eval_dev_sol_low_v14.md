# Extraction eval: dev_sol_low_v14

Run 28 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v14`, pipeline `0.27.0`, config `f02a0aed2e3f`, pricing sheet `56cd5a358696`, demand `2026-10-27T1933Z_621aafd5924d.json (621aafd5924d)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v14_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/189 (96%) | report |
| Item recall | 272/272 (100%) | ≥ 95% |
| Item precision | 272/281 (97%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 264/265 (100%) | ≥ 95% |
| Quantity exact | 265/265 (100%) | ≥ 95% |
| Intent accuracy | 265/285 (93%) | report |
| Asks: same kinds as the labels (messages with text) | 297/302 (98%) | report |
| Outcome agreement (matched items) | 272/272 (100%) | report |
| Escalation rate (extracted items) | 73/316 (23%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.7879 for 329 messages (329 LLM calls), $0.543 per 100 messages | report |
| Latency (seconds per LLM call) | median 3.9 s, max 308.5 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 250, max 2429 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 263/265 (99%) | ≥ 90% |
| model | 264/265 (100%) | ≥ 90% |
| cpu_tier | 265/265 (100%) | ≥ 90% |
| cpu_gen | 264/265 (100%) | ≥ 90% |
| ram_gb | 265/265 (100%) | ≥ 90% |
| storage_gb | 265/265 (100%) | ≥ 90% |
| screen_in | 265/265 (100%) | ≥ 90% |
| condition | 230/265 (87%) | ≥ 90% |
| device_type | 258/265 (97%) | report |
| ram_type | 265/265 (100%) | report |
| storage_type | 265/265 (100%) | report |
| touch | 265/265 (100%) | report |
| gpu | 265/265 (100%) | report |
| working | 263/265 (99%) | report |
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
| other | 53/66 (80%) |
| price_revision | 2/4 (50%) |
| question | 27/28 (96%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/3 (0%) |
| other | 10/11 (91%) | 10/10 (100%) |
| our_price | 12/12 (100%) | 12/12 (100%) |
| payment_pickup_po | 11/12 (92%) | 11/12 (92%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/2 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 45 |  |  |  |
| incomplete |  | 218 |  |  |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 8 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | condition: filled in, not stated | 35 | cf3a631e89 | | |
| 2 | item extra | 9 | 8b94d5af9d | | |
| 3 | intent other read as details_answer | 8 | 8b94d5af9d | | |
| 4 | not an offer, read as one | 8 | 8b94d5af9d | | |
| 5 | device_type: filled in, not stated | 5 | 7f90253a2c | | |
| 6 | intent decline read as question | 3 | 0d73cdc446 | | |
| 7 | ask best_price: extra | 3 | 0d73cdc446 | | |
| 8 | intent other read as question | 3 | 9a4980af76 | | |
| 9 | working: filled in, not stated | 2 | 3e4e225ba9 | | |
| 10 | brand: filled in, not stated | 2 | cc07e13085 | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 316
- items escalated: 73
- intents: 285
- intents right: 265
- asks messages: 302
- asks exact: 297
- gold offers: 181
- extracted offers: 189
- offers found: 181
- gold items: 272
- extracted items: 281
- matched items: 272
- price exact: 264
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
