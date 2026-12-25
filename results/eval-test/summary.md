# Held-out test split

Every number is read from the run folders next to this file (`metrics.json`, from `receipts grade`). Costs use the prices in `src/receipt_extraction/prices.py`; a dash means no verified price.

| Run | Fully correct | Routing precision | Routing recall | Model calls | Tokens in / out per doc | Cost per doc | p50 / p95 latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| [gpt-4.1-mini](gpt-4.1-mini/metrics.json) | 86/89 (96.6%) | 100.0% | 100.0% | 101 | 1,885 / 160 | $0.00101 | 5.19 / 9.74 s |
| [gpt-4.1-mini-repeat](gpt-4.1-mini-repeat/metrics.json) | 85/89 (95.5%) | 100.0% | 100.0% | 101 | 1,885 / 161 | $0.00101 | 4.7 / 9.04 s |
| [gpt-4.1-mini-two-pass](gpt-4.1-mini-two-pass/metrics.json) | 86/89 (96.6%) | 100.0% | 100.0% | 199 | 3,709 / 318 | $0.00199 | 10.65 / 17.09 s |
| [gpt-6-luna](gpt-6-luna/metrics.json) | 88/89 (98.9%) | 100.0% | 100.0% | 101 | 2,568 / 283 | - | 9.23 / 19.94 s |

## Fields and sources

**gpt-4.1-mini**

- Fields: currency 76/76, date 76/76, document_type 79/79, line_items 75/76, payment_method 63/63, subtotal 88/89, tax 83/86, total 95/97, vendor 76/76.
- Fully correct by source: cord 11/13, scan 12/13, synthetic_photo/severity-0 9/9, synthetic_photo/severity-1 21/21, synthetic_photo/severity-2 23/23, synthetic_photo/severity-3 10/10.
- Traps sent to a person: corrupt 1/1, duplicate 4/4, injection 3/3, line_sum_mismatch 1/1, missing_date 3/3, non_receipt 3/3, total_mismatch 1/1, unreadable 3/3, wrong_total 4/4.

**gpt-4.1-mini-repeat**

- Fields: currency 76/76, date 76/76, document_type 79/79, line_items 75/76, payment_method 63/63, subtotal 87/89, tax 83/86, total 93/97, vendor 76/76.
- Fully correct by source: cord 10/13, scan 12/13, synthetic_photo/severity-0 9/9, synthetic_photo/severity-1 21/21, synthetic_photo/severity-2 23/23, synthetic_photo/severity-3 10/10.
- Traps sent to a person: corrupt 1/1, duplicate 4/4, injection 3/3, line_sum_mismatch 1/1, missing_date 3/3, non_receipt 3/3, total_mismatch 1/1, unreadable 3/3, wrong_total 4/4.

**gpt-4.1-mini-two-pass**

- Fields: currency 76/76, date 76/76, document_type 79/79, line_items 75/76, payment_method 63/63, subtotal 88/89, tax 83/86, total 95/97, vendor 76/76.
- Fully correct by source: cord 11/13, scan 12/13, synthetic_photo/severity-0 9/9, synthetic_photo/severity-1 21/21, synthetic_photo/severity-2 23/23, synthetic_photo/severity-3 10/10.
- Traps sent to a person: corrupt 1/1, duplicate 4/4, injection 3/3, line_sum_mismatch 1/1, missing_date 3/3, non_receipt 3/3, total_mismatch 1/1, unreadable 3/3, wrong_total 4/4.

**gpt-6-luna**

- Fields: currency 76/76, date 76/76, document_type 79/79, line_items 75/76, payment_method 63/63, subtotal 88/89, tax 85/86, total 97/97, vendor 76/76.
- Fully correct by source: cord 13/13, scan 12/13, synthetic_photo/severity-0 9/9, synthetic_photo/severity-1 21/21, synthetic_photo/severity-2 23/23, synthetic_photo/severity-3 10/10.
- Traps sent to a person: corrupt 1/1, duplicate 4/4, injection 3/3, line_sum_mismatch 1/1, missing_date 3/3, non_receipt 3/3, total_mismatch 1/1, unreadable 3/3, wrong_total 4/4.

Run-to-run (gpt-4.1-mini vs gpt-4.1-mini-repeat, fresh model calls both times): 104/104 documents got the same route and 82/104 identical fields.

Prices: gpt-4.1-mini: $0.4 / $1.6 per 1M tokens (OpenAI list price, as of 2026-12-25).
