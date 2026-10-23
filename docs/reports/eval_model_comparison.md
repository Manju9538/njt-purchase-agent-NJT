# Model and effort comparison on the dev set

300 dev messages labelled by Claude (Vishal spot-checks), prompt extract_v5, output cap 4,000 tokens, 20 Oct 2026. One report per run in `eval_dev_<run>.md`. Aggregates only.

| | sol low | sol medium | sol high | luna medium | luna high | luna xhigh |
|---|---|---|---|---|---|---|
| Offer detection recall | 100% | 100% | 100% | 99% | 99% | 99% |
| Offer detection precision | 89% | 89% | 89% | 90% | 89% | 90% |
| Item recall | 100% | 100% | 100% | 99% | 99% | 96% |
| Item precision | 87% | 87% | 87% | 89% | 89% | 91% |
| Price exact | 95% | 95% | 95% | 95% | 95% | 95% |
| Quantity exact | 97% | 98% | 98% | 99% | 99% | 99% |
| Intent accuracy | 90% | 89% | 90% | 90% | 90% | 88% |
| Asks (same kinds) | 95% | 95% | 94% | 95% | 94% | 95% |
| Outcome agreement | 95% | 92% | 94% | 91% | 91% | 91% |
| Escalation rate | 23% | 23% | 22% | 24% | 23% | 25% |
| Coverage | 100% | 100% | 100% | 100% | 100% | 100% |
| Field: brand | 96% | 96% | 96% | 99% | 97% | 98% |
| Field: model | 80% | 80% | 78% | 75% | 75% | 76% |
| Field: cpu_tier | 100% | 99% | 100% | 100% | 100% | 100% |
| Field: cpu_gen | 98% | 98% | 98% | 96% | 100% | 100% |
| Field: ram_gb | 97% | 99% | 97% | 100% | 100% | 100% |
| Field: storage_gb | 100% | 100% | 100% | 100% | 100% | 100% |
| Field: screen_in | 100% | 99% | 100% | 100% | 100% | 100% |
| Field: condition | 100% | 100% | 100% | 98% | 98% | 99% |
| Field: device_type | 100% | 99% | 100% | 90% | 93% | 92% |
| Field: ram_type | 99% | 99% | 100% | 100% | 99% | 100% |
| Field: storage_type | 99% | 100% | 99% | 98% | 97% | 97% |
| Field: touch | 100% | 100% | 100% | 100% | 100% | 100% |
| Field: gpu | 98% | 98% | 98% | 98% | 98% | 97% |
| Field: gst_terms | 100% | 100% | 100% | 100% | 100% | 100% |
| Field: price_kind | 100% | 100% | 100% | 100% | 100% | 100% |
| Failed calls, first run (output cap) | 0 | 0 | 1 | 0 | 0 | 9 |
| Cost, 300 messages | $1.21 ($0.403/100) | $1.50 ($0.499/100) | $2.30 ($0.767/100) | $0.11 ($0.036/100) | $0.15 ($0.048/100) | $0.18 ($0.061/100) |
| Latency per call (median) | 5.1 s (max 27.6) | 6.5 s (max 36.5) | 11.5 s (max 54.8) | 7.0 s (max 29.5) | 9.6 s (max 215.7) | 10.4 s (max 48.9) |
| Output tokens per call | median 224, max 2019 | median 290, max 2340 | median 586, max 3768 | median 494, max 2686 | median 684, max 3680 | median 924, max 3984 |

Notes:

- Labels: before this final scoring, 70 blank cells in Claude's labels were filled as the guide says (device
  "laptop" where the message writes it, GPU as written). Only gaps the models exposed were checked, so label errors
  that hurt or help the models may remain; Vishal's spot-check is the check.
- Model name: most differences are formatting (dashes, brackets, SKU codes, styled Unicode letters), on both models.
- Device type: Luna writes "laptop" from the model name alone in about 20 items; Sol almost never does.
- Escalation rate (22-25%): mostly "Ask NJT", for processors or brands the sheet doesn't list (24 items with a newer
  or non-Core CPU, 13 Apple, 8 other brands).
- Prices, both models alike: hidden or unreadable prices ("NN???", "NNXXX") come out as round numbers, an MRP is
  taken as the price, and a letter O for a zero drops a digit. These are prompt and normaliser fixes, not a model choice.
- Failed calls: on the first run, 9 Luna xhigh calls and 1 Sol high call ran out of the 4,000 output tokens.
