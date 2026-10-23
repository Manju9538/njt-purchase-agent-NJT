# Extraction eval: holdout

Run 22 Oct 2026 by `eval/run_eval.py`, split `holdout`: 150 labelled messages (147 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v8`, pipeline `0.11.0`, config `22c15df5ab11`, pricing sheet `56cd5a358696`, demand `2026-10-22T0552Z_08766e17976d.json (08766e17976d)`, labels `bb0fff3971d3`. Aggregates only; each difference is listed in `data/out/eval_holdout_differences.csv` (gitignored).

| Metric | Result | Target (spec §15) |
|---|---|---|
| Coverage (messages with a record) | 150/150 (100%) | 100% |
| Offer detection recall | 88/95 (93%) | ≥ 95% |
| Offer detection precision | 88/90 (98%) | report |
| Item recall | 125/202 (62%) | ≥ 95% |
| Item precision | 125/127 (98%) | ≥ 90% |
| Price exact (rupees, and per piece or lot) | 105/105 (100%) | ≥ 95% |
| Quantity exact | 105/105 (100%) | ≥ 95% |
| Intent accuracy | 120/142 (85%) | report |
| Asks: same kinds as the labels (messages with text) | 142/147 (97%) | report |
| Outcome agreement (matched items) | 123/125 (98%) | report |
| Escalation rate (extracted items) | 35/127 (28%) | ≤ 15% |
| Cost (as first run; cached calls keep their cost) | $0.6124 for 150 messages (148 LLM calls), $0.408 per 100 messages | report |
| Latency (seconds per LLM call) | median 5.0 s, max 36.6 s (148 of 148 calls timed) | report |
| Output tokens per LLM call, reasoning included | median 224, max 2468 | report |

## Fields, on matched items

Blank in the labels means not stated, so a value extraction fills in counts as wrong.

| Field | Right | Target |
|---|---|---|
| brand | 105/105 (100%) | ≥ 90% |
| model | 104/105 (99%) | ≥ 90% |
| cpu_tier | 105/105 (100%) | ≥ 90% |
| cpu_gen | 105/105 (100%) | ≥ 90% |
| ram_gb | 103/105 (98%) | ≥ 90% |
| storage_gb | 103/105 (98%) | ≥ 90% |
| screen_in | 105/105 (100%) | ≥ 90% |
| condition | 105/105 (100%) | ≥ 90% |
| device_type | 102/105 (97%) | report |
| ram_type | 103/105 (98%) | report |
| storage_type | 105/105 (100%) | report |
| touch | 105/105 (100%) | report |
| gpu | 105/105 (100%) | report |
| working | 105/105 (100%) | report |
| gst_terms | 105/105 (100%) | report |
| qty | 105/105 (100%) | ≥ 95% |
| price | 105/105 (100%) | ≥ 95% |
| price_kind | 105/105 (100%) | report |

## Intent, by the labelled intent

| Intent | Right |
|---|---|
| acceptance | 2/2 (100%) |
| decline | 1/2 (50%) |
| details_answer | 5/12 (42%) |
| new_offer | 85/91 (93%) |
| other | 19/24 (79%) |
| price_revision | 0/1 (0%) |
| question | 8/10 (80%) |

## Asks, by kind (messages with text)

| Ask | Recall | Precision |
|---|---|---|
| best_price | - | 0/1 (0%) |
| other | 5/5 (100%) | 5/7 (71%) |
| our_price | 3/4 (75%) | 3/3 (100%) |
| payment_pickup_po | 4/4 (100%) | 4/4 (100%) |
| quantity_needed | 0/2 (0%) | - |
| requirements | 1/1 (100%) | 1/1 (100%) |

## Outcomes, on matched items

Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.

| gold \ extracted | ask_njt | incomplete | not_in_demand |
|---|---|---|---|
| ask_njt | 34 |  |  |
| incomplete | 1 | 48 | 1 |
| not_in_demand |  |  | 41 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | item missed | 77 | 71f51c5054 | 58 of 77 are in two long messages whose answer hit the 4,000-token output cap (cut-off JSON); 19 across 6 others (12 in one) | Raise the text output cap; review the 6 others in the differences file |
| 2 | offer missed | 7 | 71f51c5054 | 2 of 7 are the two cut-off messages | As above |
| 3 | intent details_answer read as other | 6 | 94480c5167 | Likely offers split across messages (rule 9): a follow-up read as chat | Prompt examples of split offers; more of them in the dev set |
| 4 | intent new_offer read as other | 4 | 456361c125 | | |
| 5 | intent other read as question | 4 | f357f8cf90 | Possibly the 22 Oct rule (requests and buy requests are questions) against labels made before it | Vishal to check against the guide |
| 6 | device_type: filled in, not stated | 3 | 6ff8d027e9 | | |
| 7 | ask quantity_needed: missed | 2 | 7569c9f3bd | | |
| 8 | extraction failed | 2 | 71f51c5054 | Output cap: cut-off JSON (json_invalid, EOF while parsing) | Raise the cap; count a cut-off answer as its own failure, with its cost |
| 9 | intent new_offer read as None | 2 | 71f51c5054 | The two cut-off messages | As above |
| 10 | not an offer, read as one | 2 | 1d4a4508fc | | |

## Counts

- messages: 150
- covered: 150
- unclear (not scored): 3
- items extracted (all): 127
- items escalated: 35
- intents: 142
- intents right: 120
- asks messages: 147
- asks exact: 142
- gold offers: 95
- extracted offers: 90
- offers found: 88
- gold items: 202
- extracted items: 127
- matched items: 125
- price exact: 105
- unclear items (fields not scored): 20
- revisions (items not scored): 1
