# Extraction eval: holdout_v2

Run 23 Oct 2026 by `eval/run_eval.py`, split `holdout`: 300 labelled messages (297 scored). Model `gpt-6.1-sol`, effort `low`, prompt `extract_v9`, pipeline `0.14.0`, config `158dbae3a337`, pricing sheet `56cd5a358696`, demand `2026-10-22T0552Z_08766e17976d.json (08766e17976d)`, labels `54c16aeb7846`. Aggregates only; each difference is listed in `data/out/eval_holdout_v2_differences.csv` (gitignored).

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
| model | 447/485 (92%) | ≥ 90% |
| cpu_tier | 484/485 (100%) | ≥ 90% |
| cpu_gen | 483/485 (100%) | ≥ 90% |
| ram_gb | 485/485 (100%) | ≥ 90% |
| storage_gb | 485/485 (100%) | ≥ 90% |
| screen_in | 483/485 (100%) | ≥ 90% |
| condition | 485/485 (100%) | ≥ 90% |
| device_type | 480/485 (99%) | report |
| ram_type | 484/485 (100%) | report |
| storage_type | 485/485 (100%) | report |
| touch | 485/485 (100%) | report |
| gpu | 427/485 (88%) | report |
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
| incomplete | 1 | 281 | 2 |  |
| needs_human |  |  | 5 |  |
| not_in_demand |  |  | 2 | 141 |

## Top failure modes

The example is a message id (first 10 characters) to look up in the differences file. Suspected causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.

| # | Failure | Count | Example | Suspected cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | gpu: wrong | 58 | 819dd806e6 | Scoring, not reading: 53 of the 58 match the label once spacing, case and punctuation are ignored; 45 of them are in two long lists. 5 are real differences | Done 24 Oct: compared by numbers, else letters; rescored in `eval_holdout_v2_rescored.md`: 484/485 |
| 2 | model: wrong | 38 | d9174b427a | All in 4 long lists (13, 9, 8, 8 per message): 21 share a number with the label but differ in words, 17 differ entirely. A labelling convention for list models, or items matched to the wrong row: needs the labeller's eye (Claude doesn't open the holdout) | Reviewed 24 Oct: the labels wrote product codes before the model and the iMac lists without year and display; the scorer now ignores those (DEC-051 widened); rescored: 483/485 |
| 3 | intent details_answer read as other | 10 | 239327b366 | Offers sent in pieces: with #6, 17 of 32 follow-ups that complete an offer were missed. `extract_v9`'s rule took dev to 17/17, so it fits dev's examples more than the general case | Not tuned on the holdout (Vishal, 23 Oct: no overfitting). In the agent, the follow-up's detail isn't merged, so the agent asks for it again |
| 4 | item extra | 7 | dbed967155 | Mostly the same messages as #6 and #7: a follow-up read as a new offer | As #3 |
| 5 | qty: filled in, not stated | 6 | 4bd40513d0 | | |
| 6 | intent details_answer read as new_offer | 5 | f6652982ca | As #3 | As #3 |
| 7 | not an offer, read as one | 4 | dbed967155 | | |
| 8 | intent question read as other | 4 | 8ba17867a6 | | |
| 9 | ask our_price: missed | 3 | 0ec36dbe8a | | |
| 10 | item missed | 3 | a4839b67b0 | | |

## Notes (filled in by Claude, 23 Oct, from counts only)

- The 20 long lists (15+ config lines, 362 of the 544 labelled items) lost no item: every missed item is in a short message. The 16,000-token cap holds them (DEC-052); none has more than 50 processor lines, so none was read in parts (DEC-053).
- The escalation rate (22%) is pricing coverage, not reading: of the 121 escalated items, 109 go to Ask NJT. Brands the template doesn't price (Acer 17, Asus 16, four other brands 5; P10), Apple-silicon Macs (27; P19), and configs the sheet or template has no row for (45). 12 need a person.
- Against holdout v1 (`eval_holdout.md`, prompt `extract_v8`, 4,000-token cap): item recall 62% → 99%, offer recall 93% → 99%, intent 85% → 89%, asks 97% → 98%, escalations 28% → 22%.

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
