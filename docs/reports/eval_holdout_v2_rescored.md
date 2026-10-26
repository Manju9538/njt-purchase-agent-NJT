# Extraction eval: holdout_v2_rescored


**Second scoring of holdout v2** (24 Oct, Vishal's go). The extraction answers are the first run's, from the cache; only the comparison changed. Claude reviewed the first run's model and GPU differences (Vishal, 24 Oct: the model under test is OpenAI's, so Claude may read the holdout). Model: a product code before the model ("82K2022YIN Gaming 3"), a year and display words ("iMac Retina 5K, 2019") no longer count, as DEC-051 already said for a code after it: 447 → 483 of 485. GPU: compared by its numbers, or its letters without "graphics" ("RTX2050 4GB" = "rtx 2050 4gb"): 427 → 484 of 485. Everything else is as in `eval_holdout_v2.md`. From here the holdout isn't unseen by whoever tunes the prompts.

Run 24 Oct 2026 by `eval/run_eval.py`, split `holdout`: 300 labelled messages (297 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v9`, pipeline `0.14.0`, config `3f6356c04047`, pricing sheet `56cd5a358696`, demand `2026-10-24T0949Z_02e0b82dfdcb.json (02e0b82dfdcb)`, labels `54c16aeb7846`. Aggregates only; each difference is listed in `data/out/eval_holdout_v2_rescored_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 300/300 (100%) | 100% |
| Offer detection recall | 148/149 (99%) | ≥ 95% |
| Offer detection precision | 148/152 (97%) | report |
| Item recall | 541/544 (99%) | ≥ 95% |
| Item precision | 541/548 (99%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 485/485 (100%) | ≥ 95% |
| Quantity exact | 479/485 (99%) | ≥ 95% |
| Intent accuracy | 227/254 (89%) | report |
| Asks: same kinds as the labels (messages with text) | 290/297 (98%) | report |
| Outcome agreement (matched items) | 535/541 (99%) | report |
| Escalation rate (extracted items) | 121/551 (22%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $1.7608 for 300 messages (300 LLM calls), $0.587 per 100 messages | report |
| Latency (seconds per LLM call) | median 4.5 s, max 100.4 s (300 of 300 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 188, max 8003 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 484/485 (100%) | ≥ 90% |
| model | 483/485 (100%) | ≥ 90% |
| cpu_tier | 484/485 (100%) | ≥ 90% |
| cpu_gen | 483/485 (100%) | ≥ 90% |
| ram_gb | 485/485 (100%) | ≥ 90% |
| storage_gb | 485/485 (100%) | ≥ 90% |
| screen_in | 485/485 (100%) | ≥ 90% |
| condition | 485/485 (100%) | ≥ 90% |
| device_type | 480/485 (99%) | report |
| ram_type | 484/485 (100%) | report |
| storage_type | 485/485 (100%) | report |
| touch | 485/485 (100%) | report |
| gpu | 484/485 (100%) | report |
| working | 485/485 (100%) | report |
| gst_terms | 484/485 (100%) | report |
| qty | 479/485 (99%) | ≥ 95% |
| price | 485/485 (100%) | ≥ 95% |
| price_kind | 485/485 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| decline | 4/4 (100%) |
| details_answer | 15/32 (47%) |
| new_offer | 131/133 (98%) |
| other | 50/51 (98%) |
| price_revision | 1/1 (100%) |
| question | 26/33 (79%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/1 (0%) |
| other | 10/10 (100%) | 10/12 (83%) |
| our_price | 14/17 (82%) | 14/14 (100%) |
| payment_pickup_po | 10/10 (100%) | 10/11 (91%) |
| quantity_needed | 1/1 (100%) | 1/3 (33%) |
| requirements | 1/2 (50%) | 1/1 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | needs_human | not_in_demand |
|---|---|---|---|---|
| ask_njt | 108 | 1 |  |  |
| incomplete | 1 | 282 | 2 |  |
| needs_human |  |  | 5 |  |
| not_in_demand |  |  | 2 | 140 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | intent details_answer read as other | 10 | 239327b366 | | |
| 2 | item extra | 7 | dbed967155 | | |
| 3 | qty: filled in, not stated | 6 | 4bd40513d0 | | |
| 4 | intent details_answer read as new_offer | 5 | f6652982ca | | |
| 5 | not an offer, read as one | 4 | dbed967155 | | |
| 6 | intent question read as other | 4 | 8ba17867a6 | | |
| 7 | ask our_price: missed | 3 | 0ec36dbe8a | | |
| 8 | item missed | 3 | a4839b67b0 | | |
| 9 | device_type: filled in, not stated | 3 | 73f769ef0f | | |
| 10 | ask quantity_needed: extra | 2 | 0ec36dbe8a | | |

## Counts

- messages: 300
- covered: 300
- items extracted (all): 551
- items escalated: 121
- intents: 254
- intents right: 227
- asks messages: 297
- asks exact: 290
- gold offers: 149
- extracted offers: 152
- offers found: 148
- gold items: 544
- extracted items: 548
- matched items: 541
- unclear items (fields not scored): 56
- price exact: 485
- unclear (not scored): 3
- revisions (items not scored): 1
