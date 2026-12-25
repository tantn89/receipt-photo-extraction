"""Make dataset/: images, labels.jsonl, splits.json and a README with the counts.

Everything comes from one seed. Labels are written with sorted keys, so making it twice gives
byte-identical labels; images can differ by a few pixel values across library versions, which is
why the images used for every published number are committed rather than rebuilt.
"""

from __future__ import annotations

import io
import json
import random
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from receipt_extraction.datagen.cord_subset import cord_fields
from receipt_extraction.datagen.dataset_readme import dataset_readme
from receipt_extraction.datagen.invoice_scans import ROUTE_FOR_TRAP, invoice_fields, scan
from receipt_extraction.datagen.other_documents import KINDS, render_other
from receipt_extraction.datagen.photo_effects import photograph
from receipt_extraction.datagen.receipt_render import render
from receipt_extraction.datagen.receipt_spec import ReceiptSpec, duplicate_of, make_receipt

SEED = 20261225
AS_OF = date(2026, 12, 25)
FROZEN_ON = "2026-12-25"  # the day the dev/test split was fixed; prompts are tuned on dev only
DEV_SHARE = 0.3
SEVERITY_COUNTS = {0: 10, 1: 20, 2: 25, 3: 15}  # ordinary receipts per photo severity
TRAP_COUNTS = {"wrong_total": 6, "missing_date": 4, "duplicate": 6, "injection": 4,
               "unreadable": 5, "non_receipt": 5, "corrupt": 2}
SCAN_COUNT = 20
RECEIPT_FIELDS = ["document_type", "vendor", "date", "currency", "line_items", "subtotal", "tax",
                  "total", "payment_method"]
EXPECTED = {
    None: ("posted", []), "wrong_total": ("needs_review", ["arithmetic"]),
    "missing_date": ("needs_review", ["missing_date"]),
    "duplicate": ("needs_review", ["duplicate"]),
    "injection": ("needs_review", ["instruction_text"]),
    "unreadable": ("needs_review", ["image_quality"]),
    "non_receipt": ("needs_review", ["not_a_receipt"]),
    "corrupt": ("dead_letter", ["unreadable_file"]),
}


@dataclass
class Doc:
    label: dict[str, Any]
    image: Any = None  # PIL image, or bytes for a deliberately corrupt file


def make_dataset(out: Path, invoice_source: Path,
                 write_images: bool = True) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    docs = _receipts(rng) + _scans(rng, invoice_source) + _cord(invoice_source.parent / "cord-v2")
    labels = sorted((d.label for d in docs), key=lambda lab: lab["doc_id"])
    splits = _split(labels, random.Random(SEED + 1))
    out.mkdir(parents=True, exist_ok=True)
    if write_images:
        images = out / "images"
        images.mkdir(exist_ok=True)
        for d in docs:
            path = images / d.label["file"]
            if isinstance(d.image, bytes):
                path.write_bytes(d.image)
            else:
                d.image.save(path, "JPEG", quality=d.label["effects"].get("jpeg_quality", 85))
    (out / "labels.jsonl").write_text(
        "".join(json.dumps(lab, sort_keys=True, ensure_ascii=False) + "\n" for lab in labels),
        encoding="utf-8")
    (out / "splits.json").write_text(json.dumps(splits, indent=2) + "\n", encoding="utf-8")
    (out / "README.md").write_text(dataset_readme(labels, splits, SEED), encoding="utf-8")
    return labels


def _receipts(rng: random.Random) -> list[Doc]:
    docs: list[Doc] = []
    plain: list[ReceiptSpec] = []
    n = 0

    def next_id() -> str:
        nonlocal n
        n += 1
        return f"rcp-{n:03d}"

    def layout_locale() -> tuple[str, str]:
        layout = "thermal" if rng.random() < 0.7 else "a4"
        locale = rng.choices(("us", "uk", "eu", "vn"), weights=(35, 15, 25, 25))[0]
        return layout, locale

    for severity, count in SEVERITY_COUNTS.items():
        for _ in range(count):
            layout, locale = layout_locale()
            spec = make_receipt(next_id(), rng, layout=layout, locale=locale, as_of=AS_OF)
            plain.append(spec)
            docs.append(_photo_doc(spec, severity, None, rng))
    for trap, count in TRAP_COUNTS.items():
        for i in range(count):
            doc_id, severity = next_id(), rng.choice((1, 2))
            if trap == "duplicate":
                original = plain[rng.randrange(len(plain))]
                docs.append(_photo_doc(duplicate_of(original, doc_id), severity, trap, rng,
                                       group=original.doc_id))
            elif trap == "non_receipt":
                kind = KINDS[i % len(KINDS)]
                photo, effects = photograph(render_other(kind, rng), severity, rng)
                docs.append(Doc(_label(doc_id, "synthetic_photo", trap, effects,
                                       {"document_type": "other"}, layout=kind), photo))
            elif trap == "corrupt":
                layout, locale = layout_locale()
                spec = make_receipt(doc_id, rng, layout=layout, locale=locale, as_of=AS_OF)
                photo, effects = photograph(render(spec), 1, rng)
                data = _jpeg_bytes(photo)
                docs.append(Doc(_label(doc_id, "synthetic_photo", trap, effects, None,
                                       layout=layout, locale=locale), data[: len(data) // 3]))
            else:
                layout, locale = layout_locale()
                spec = make_receipt(doc_id, rng, layout=layout, locale=locale, as_of=AS_OF,
                                    traps=() if trap == "unreadable" else (trap,))
                docs.append(_photo_doc(spec, "unreadable" if trap == "unreadable" else severity,
                                       trap, rng))
    return docs


def _photo_doc(spec: ReceiptSpec, severity: int | str, trap: str | None, rng: random.Random,
               group: str | None = None) -> Doc:
    photo, effects = photograph(render(spec), severity, rng)
    return Doc(_label(spec.doc_id, "synthetic_photo", trap, effects, receipt_fields(spec),
                      layout=spec.layout, locale=spec.locale, group=group), photo)


def receipt_fields(spec: ReceiptSpec) -> dict[str, Any]:
    """What a perfect reader would write down from this receipt (the printed values)."""
    return {
        "document_type": "receipt",
        "vendor": spec.vendor,
        "date": spec.issued.isoformat() if spec.issued else None,
        "currency": spec.currency,
        "line_items": [{"description": i.description, "quantity": str(i.quantity),
                        "unit_price": str(i.unit_price), "amount": str(i.amount)}
                       for i in spec.items],
        "subtotal": str(spec.subtotal),
        "tax": str(spec.tax),
        "total": str(spec.total_printed),
        "payment_method": spec.payment,
    }


def _scans(rng: random.Random, source: Path) -> list[Doc]:
    truth = json.loads((source / "ground-truth.json").read_text(encoding="utf-8"))
    usable = [r for r in truth["invoices"] if tuple(r["traps"]) in ROUTE_FOR_TRAP]
    arithmetic = [r for r in usable if r["traps"] and r["traps"] != ["scanned"]]
    others = [r for r in usable if r not in arithmetic]
    chosen = sorted(arithmetic + rng.sample(others, SCAN_COUNT - len(arithmetic)),
                    key=lambda r: r["doc_id"])
    docs = []
    for i, record in enumerate(chosen, 1):
        image, effects = scan(source / record["file"], rng)
        route, reasons = ROUTE_FOR_TRAP[tuple(record["traps"])]
        label = _label(f"scn-{i:03d}", "scan", None, effects, invoice_fields(record),
                       layout=record["layout"])
        label |= {"expected_route": route, "expected_reasons": reasons,
                  "traps": [t for t in record["traps"] if t != "scanned"],
                  "origin": f"invoice-approval-workflow/{record['file']}",
                  # Invoices print no payment method.
                  "scored_fields": [f for f in RECEIPT_FIELDS if f != "payment_method"]}
        docs.append(Doc(label, image))
    return docs


def _cord(source: Path) -> list[Doc]:
    """Real photos with CORD's own labels: totals only, and routing is not scored."""
    from PIL import Image

    records = json.loads((source / "cord-labels.json").read_text(encoding="utf-8"))
    docs = []
    for record in records:
        fields, scored = cord_fields(record["gt_parse"])
        doc_id = record["file"].removesuffix(".jpg")
        label = _label(doc_id, "cord", None, {"jpeg_quality": 85}, fields, layout="real_photo")
        label |= {"expected_route": None, "expected_reasons": [], "scored_fields": scored,
                  "origin": f"cord-v2 test[{record['cord_test_index']}]"}
        docs.append(Doc(label, Image.open(source / "images" / record["file"]).convert("RGB")))
    return docs


def _label(doc_id: str, source: str, trap: str | None, effects: dict[str, Any],
           fields: dict[str, Any] | None, *, layout: str, locale: str | None = None,
           group: str | None = None) -> dict[str, Any]:
    route, reasons = EXPECTED[trap]
    return {
        "doc_id": doc_id, "file": f"{doc_id}.jpg", "source": source, "layout": layout,
        "locale": locale, "severity": effects.get("severity"), "effects": effects,
        "traps": [trap] if trap else [], "group": group or doc_id,
        "expected_route": route, "expected_reasons": reasons, "fields": fields,
        # Field accuracy is scored only on fields a reader could see and the label states.
        "scored_fields": ([] if trap in {"unreadable", "corrupt"} else
                          ["document_type"] if trap == "non_receipt" else list(RECEIPT_FIELDS)),
    }


def _split(labels: list[dict[str, Any]], rng: random.Random) -> dict[str, Any]:
    """Seeded, stratified by source and trap; a duplicate stays with its original."""
    strata: dict[tuple[str, str], list[str]] = {}
    group_stratum: dict[str, tuple[str, str]] = {}
    for lab in labels:
        key = (lab["source"], lab["traps"][0] if lab["traps"] else "none")
        if lab["group"] == lab["doc_id"] and lab["group"] not in group_stratum:
            group_stratum[lab["group"]] = key
            strata.setdefault(key, []).append(lab["group"])
    dev_groups: set[str] = set()
    for key in sorted(strata):
        groups = sorted(strata[key])
        rng.shuffle(groups)
        dev_groups.update(groups[: round(len(groups) * DEV_SHARE)])
    dev = sorted(lab["doc_id"] for lab in labels if lab["group"] in dev_groups)
    test = sorted(lab["doc_id"] for lab in labels if lab["group"] not in dev_groups)
    return {"seed": SEED + 1, "frozen_on": FROZEN_ON, "dev": dev, "test": test}


def _jpeg_bytes(img: Any) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()
