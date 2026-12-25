"""The committed dataset: reproducible labels, sound arithmetic, a split that keeps traps honest."""

import json
import random
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from receipt_extraction.datagen.make_dataset import make_dataset
from receipt_extraction.datagen.receipt_spec import make_receipt

DATASET = Path(__file__).parent.parent / "dataset"


def labels() -> list[dict[str, Any]]:
    lines = (DATASET / "labels.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_regenerating_from_the_seed_gives_byte_identical_labels(tmp_path: Path) -> None:
    make_dataset(tmp_path, DATASET / "sources" / "invoice-approval-workflow", write_images=False)
    for name in ("labels.jsonl", "splits.json"):
        assert (tmp_path / name).read_bytes() == (DATASET / name).read_bytes(), name


def test_every_label_has_an_image_and_one_expected_route() -> None:
    for lab in labels():
        assert (DATASET / "images" / lab["file"]).is_file(), lab["file"]
        assert lab["expected_route"] in {"posted", "needs_review", "dead_letter", None}
        if lab["expected_route"] == "needs_review":
            assert lab["expected_reasons"], lab["doc_id"]


def test_printed_amounts_add_up_except_where_a_trap_says_otherwise() -> None:
    for lab in labels():
        f = lab["fields"]
        if lab["source"] == "cord" or not f or f.get("document_type") != "receipt":
            continue
        items = sum(Decimal(i["amount"]) for i in f["line_items"])
        assert items == Decimal(f["subtotal"]), lab["doc_id"]
        adds_up = Decimal(f["subtotal"]) + Decimal(f["tax"]) == Decimal(f["total"])
        assert adds_up == ("wrong_total" not in lab["traps"]), lab["doc_id"]


def test_slash_dates_cannot_be_read_two_ways() -> None:
    for lab in labels():
        if lab["fields"] and lab["fields"].get("date") and lab["source"] == "synthetic_photo":
            assert date.fromisoformat(lab["fields"]["date"]).day > 12


def test_a_duplicate_is_in_the_same_split_as_its_original() -> None:
    splits = json.loads((DATASET / "splits.json").read_text(encoding="utf-8"))
    dev = set(splits["dev"])
    assert not dev & set(splits["test"])
    for lab in labels():
        if lab["traps"] == ["duplicate"]:
            assert (lab["doc_id"] in dev) == (lab["group"] in dev)


def test_every_trap_kind_is_in_the_held_out_test_split() -> None:
    splits = json.loads((DATASET / "splits.json").read_text(encoding="utf-8"))
    test = set(splits["test"])
    kinds = Counter(lab["traps"][0] for lab in labels() if lab["traps"] and lab["doc_id"] in test)
    assert set(kinds) >= {"wrong_total", "missing_date", "duplicate", "injection", "unreadable",
                          "non_receipt", "corrupt"}


@pytest.mark.parametrize("locale", ["us", "uk", "eu", "vn"])
def test_vnd_has_no_minor_unit_and_others_have_cents(locale: str) -> None:
    spec = make_receipt("t", random.Random(1), layout="thermal", locale=locale,
                        as_of=date(2026, 12, 25))
    exponent = spec.total_printed.as_tuple().exponent
    assert exponent == (0 if spec.currency == "VND" else -2)
