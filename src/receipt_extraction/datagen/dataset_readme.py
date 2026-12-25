"""The dataset README: counts per source, trap and split, and where each label comes from."""

from __future__ import annotations

from collections import Counter
from typing import Any


def dataset_readme(labels: list[dict[str, Any]], splits: dict[str, Any], seed: int) -> str:
    dev = set(splits["dev"])
    by_kind = Counter((lab["source"], lab["traps"][0] if lab["traps"] else "none",
                       "dev" if lab["doc_id"] in dev else "test") for lab in labels)
    severities = Counter(str(lab["severity"]) for lab in labels
                         if lab["source"] == "synthetic_photo")
    rows = sorted({(s, t) for s, t, _ in by_kind})
    table = "\n".join(f"| {s} | {t} | {by_kind[(s, t, 'dev')]} | {by_kind[(s, t, 'test')]} |"
                      for s, t in rows)
    sev = ", ".join(f"{k}: {v}" for k, v in sorted(severities.items()))
    return f"""# Dataset

Made by `uv run receipts make-dataset` (seed {seed}). {len(labels)} documents:
{len(dev)} in `dev` (prompt work) and {len(splits['test'])} in `test` (held out, frozen on
{splits['frozen_on']}). Do not tune anything on `test`.

| Source | Trap | Dev | Test |
|---|---|---:|---:|
{table}

Photo severity (synthetic photos): {sev}.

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
"""
