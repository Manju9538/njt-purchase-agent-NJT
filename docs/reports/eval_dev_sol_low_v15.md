# Extraction eval: dev_sol_low_v15

Run 28 Oct 2026 by `eval/run_eval.py`, split `dev`: 329 labelled messages (302 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v15`, pipeline `0.27.0`, config `f02a0aed2e3f`, pricing sheet `56cd5a358696`, demand `2026-10-27T1933Z_621aafd5924d.json (621aafd5924d)`, labels `ede39394ebc1`. Aggregates only; each difference is listed in `data/out/eval_dev_sol_low_v15_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 329/329 (100%) | 100% |
| Offer detection recall | 181/181 (100%) | ≥ 95% |
| Offer detection precision | 181/188 (96%) | report |
| Item recall | 266/272 (98%) | ≥ 95% |
| Item precision | 266/274 (97%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 258/259 (100%) | ≥ 95% |
| Quantity exact | 259/259 (100%) | ≥ 95% |
| Intent accuracy | 270/285 (95%) | report |
| Asks: same kinds as the labels (messages with text) | 296/302 (98%) | report |
| Outcome agreement (matched items) | 266/266 (100%) | report |
| Escalation rate (extracted items) | 63/313 (20%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.7843 for 329 messages (329 LLM calls), $0.542 per 100 messages | report |
| Latency (seconds per LLM call) | median 3.8 s, max 163.9 s (329 of 329 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 251, max 1858 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 257/259 (99%) | ≥ 90% |
| model | 256/259 (99%) | ≥ 90% |
| cpu_tier | 258/259 (100%) | ≥ 90% |
| cpu_gen | 252/259 (97%) | ≥ 90% |
| ram_gb | 259/259 (100%) | ≥ 90% |
| storage_gb | 259/259 (100%) | ≥ 90% |
| screen_in | 259/259 (100%) | ≥ 90% |
| condition | 257/259 (99%) | ≥ 90% |
| device_type | 254/259 (98%) | report |
| ram_type | 259/259 (100%) | report |
| storage_type | 259/259 (100%) | report |
| touch | 259/259 (100%) | report |
| gpu | 258/259 (100%) | report |
| working | 259/259 (100%) | report |
| gst_terms | 259/259 (100%) | report |
| qty | 259/259 (100%) | ≥ 95% |
| price | 258/259 (100%) | ≥ 95% |
| price_kind | 259/259 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 1/1 (100%) |
| decline | 0/3 (0%) |
| details_answer | 16/17 (94%) |
| new_offer | 166/166 (100%) |
| other | 57/66 (86%) |
| price_revision | 3/4 (75%) |
| question | 27/28 (96%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/3 (0%) |
| other | 10/11 (91%) | 10/10 (100%) |
| our_price | 12/12 (100%) | 12/12 (100%) |
| payment_pickup_po | 11/12 (92%) | 11/12 (92%) |
| quantity_needed | 2/2 (100%) | 2/2 (100%) |
| requirements | 2/2 (100%) | 2/3 (67%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 45 |  |  |  |
| incomplete |  | 212 |  |  |
| needs_human |  |  | 1 |  |
| not_in_demand |  |  |  | 8 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | item extra | 8 | 4b00ec7584 | | |
| 2 | not an offer, read as one | 7 | 4b00ec7584 | | |
| 3 | intent other read as details_answer | 6 | 4b00ec7584 | | |
| 4 | item missed | 6 | 6817ffb821 | | |
| 5 | cpu_gen: missed | 6 | 6817ffb821 | | |
| 6 | intent decline read as question | 3 | 0d73cdc446 | | |
| 7 | ask best_price: extra | 3 | 0d73cdc446 | | |
| 8 | device_type: filled in, not stated | 3 | cf2f94f78e | | |
| 9 | condition: missed | 2 | 0282b8f98d | | |
| 10 | brand: filled in, not stated | 2 | cc07e13085 | | |

## Counts

- messages: 329
- covered: 329
- items extracted (all): 313
- items escalated: 63
- intents: 285
- intents right: 270
- asks messages: 302
- asks exact: 296
- gold offers: 181
- extracted offers: 188
- offers found: 181
- gold items: 272
- extracted items: 274
- matched items: 266
- price exact: 258
- unclear items (fields not scored): 7
- unclear (not scored): 27
- revisions (items not scored): 4
