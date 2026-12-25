# Dataset

Made by `uv run receipts make-dataset` (seed 20261225). 152 documents:
48 in `dev` (prompt work) and 104 in `test` (held out, frozen on
2026-12-25). Do not tune anything on `test`.

| Source | Trap | Dev | Test |
|---|---|---:|---:|
| cord | none | 9 | 21 |
| scan | line_sum_mismatch | 1 | 1 |
| scan | none | 5 | 11 |
| scan | total_mismatch | 1 | 1 |
| synthetic_photo | corrupt | 1 | 1 |
| synthetic_photo | duplicate | 2 | 4 |
| synthetic_photo | injection | 1 | 3 |
| synthetic_photo | missing_date | 1 | 3 |
| synthetic_photo | non_receipt | 2 | 3 |
| synthetic_photo | none | 21 | 49 |
| synthetic_photo | unreadable | 2 | 3 |
| synthetic_photo | wrong_total | 2 | 4 |

Photo severity (synthetic photos): 0: 10, 1: 34, 2: 38, 3: 15, unreadable: 5.

## Where the labels come from

- **synthetic_photo**: receipts drawn from a seeded spec (`src/receipt_extraction/datagen/`), so
  the label is the spec itself: exact, not read back by anyone. The render is then degraded to
  look photographed (`photo_effects.py`), with every parameter stored under `effects`. Traps have
  a known answer: `expected_route` and `expected_reasons`.
- **scan**: invoices from [invoice-approval-workflow](https://github.com/tantn89/invoice-approval-workflow)
  (MIT licence), copied with their ground truth into `sources/invoice-approval-workflow/` and
  rasterised like a scanner (`invoice_scans.py`). Labels are that repo's generator ground truth.
- `fields` hold what is printed, e.g. the printed total on a `wrong_total` receipt; the checks,
  not the reader, are expected to catch the mismatch.
- **cord**: 30 real receipt photos from the [CORD v2](https://github.com/clovaai/cord) test split
  (Park et al., 2019; CC BY 4.0), copied into `sources/cord-v2/` as JPEG. Labels are CORD's own
  human annotations; they have no store name or date, so only the totals they state are scored,
  and routing is not scored (`expected_route: null`).
- `scored_fields` lists what is scored per document: nothing for unreadable or corrupt files,
  only `document_type` for things that are not receipts.

## Limits

Synthetic photos are easier than real ones: one font family, clean paper, no creases, no
handwriting. Slash dates use a day above 12, so they are unambiguous. The CORD subset is the
reality check, and it is small.
