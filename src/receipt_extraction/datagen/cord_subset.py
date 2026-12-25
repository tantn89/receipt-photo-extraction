"""A small real-photo reality check: 30 receipts from the CORD v2 test split (CC BY 4.0).

CORD v2: Park et al., "CORD: A Consolidated Receipt Dataset for Post-OCR Parsing", 2019,
https://github.com/clovaai/cord, data at https://huggingface.co/datasets/naver-clova-ix/cord-v2.
Licensed CC BY 4.0. These are real receipt photos from Indonesian shops, labelled by the CORD
authors; no store name or date is labelled, so only the totals are scored.

Run once, with pyarrow only for this step (it is not a project dependency):

    uv run --with pyarrow==26.0.1 python -m receipt_extraction.datagen.cord_subset test.parquet

It writes dataset/sources/cord-v2/: the chosen images, their raw CORD labels and SOURCE.txt.
"""

from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path
from typing import Any

from PIL import Image

SEED = 20261225
COUNT = 30
OUT = Path("dataset/sources/cord-v2")
LONG_SIDE = 1400  # same as the synthetic photos: what a phone upload is usually resized to


def amount(raw: object) -> str | None:
    """CORD writes IDR with "." or "," as thousands separators: "60.000", "1,234,000"."""
    if not isinstance(raw, str):
        return None
    digits = raw.replace(".", "").replace(",", "").replace(" ", "").lstrip("-")
    return digits if digits.isdigit() else None


def cord_fields(gt_parse: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Map a CORD label to this project's fields; return the fields that can be scored."""
    sub = gt_parse.get("sub_total") or {}
    total = gt_parse.get("total") or {}
    fields: dict[str, Any] = {
        "document_type": "receipt", "currency": "IDR",
        "subtotal": amount(sub.get("subtotal_price")) if isinstance(sub, dict) else None,
        "tax": amount(sub.get("tax_price")) if isinstance(sub, dict) else None,
        "total": amount(total.get("total_price")) if isinstance(total, dict) else None,
    }
    scored = [name for name in ("subtotal", "tax", "total") if fields[name] is not None]
    return fields, scored


def main(parquet: str) -> int:
    import pyarrow.parquet as pq  # only needed for this one-off import

    rows = pq.read_table(parquet).to_pylist()
    # Only receipts whose total is labelled: without it there is nothing to score.
    with_total = [i for i, r in enumerate(rows)
                  if "total" in cord_fields(json.loads(r["ground_truth"])["gt_parse"])[1]]
    chosen = sorted(random.Random(SEED).sample(with_total, COUNT))
    (OUT / "images").mkdir(parents=True, exist_ok=True)
    labels = []
    for n, index in enumerate(chosen, 1):
        row = rows[index]
        name = f"cord-{n:03d}.jpg"
        img = Image.open(io.BytesIO(row["image"]["bytes"])).convert("RGB")
        img.thumbnail((LONG_SIDE, LONG_SIDE))
        img.save(OUT / "images" / name, "JPEG", quality=85)
        labels.append({"file": name, "cord_test_index": index,
                       "gt_parse": json.loads(row["ground_truth"])["gt_parse"]})
    (OUT / "cord-labels.json").write_text(json.dumps(labels, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
    (OUT / "SOURCE.txt").write_text(
        "30 images from the CORD v2 test split (naver-clova-ix/cord-v2 on Hugging Face),\n"
        "chosen with seed 20261225. Licence: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).\n"
        "Citation: Park et al., CORD: A Consolidated Receipt Dataset for Post-OCR Parsing, 2019.\n"
        "Images are re-encoded as JPEG (quality 85, long side at most 1400 px); nothing else is\n"
        "changed. cord-labels.json holds their original gt_parse labels.\n",
        encoding="utf-8")
    print(json.dumps({"images": len(labels), "out": OUT.as_posix()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
