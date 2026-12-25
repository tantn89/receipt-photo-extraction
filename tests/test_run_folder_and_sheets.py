"""`receipts run`: new files only, CSV always, Sheet rows at most once per key."""

import csv
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from receipt_extraction.llm_client import ModelReply, ModelUnavailableError
from receipt_extraction.pipeline import Settings
from receipt_extraction.run_folder import run_folder
from receipt_extraction.sheets_ledger import POSTED_TAB, REVIEW_TAB, SheetsLedger
from receipt_extraction.state import StateStore

DATASET = Path(__file__).parent.parent / "dataset"
LABELS = [json.loads(line) for line in
          (DATASET / "labels.jsonl").read_text(encoding="utf-8").splitlines()]
SETTINGS = Settings(today=date(2026, 12, 25))
ANSWER = {"document_type": "receipt", "legible": True, "vendor": "Shop", "date": "2026-08-23",
          "currency": "USD", "line_items": [], "subtotal": "10.00", "tax": "0.80",
          "discount": None, "tip": None, "total": "10.80", "payment_method": "Cash",
          "instruction_text": []}


class FakeModel:
    """Answers every image with the same receipt; can be told to fail."""

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.calls = fail, 0

    def complete(self, model: str, messages: list[dict[str, Any]],
                 response_format: dict[str, Any] | None = None) -> ModelReply:
        self.calls += 1
        if self.fail:
            raise ModelUnavailableError("down")
        return ModelReply(model, json.dumps(ANSWER), 1000, 50, 1.0)


class FakeSheets:
    """Enough of the Sheets v4 API for the ledger: tabs, read a column, append rows."""

    def __init__(self) -> None:
        self.tabs: dict[str, list[list[str]]] = {}

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        path = unquote(url.split("/spreadsheets/", 1)[1].split("/", 1)[-1].split("?")[0])
        body = kwargs.get("json") or {}
        if method == "GET" and "values" not in path:
            return Reply({"sheets": [{"properties": {"title": t}} for t in self.tabs]})
        if path.endswith(":batchUpdate"):
            for req in body["requests"]:
                self.tabs[req["addSheet"]["properties"]["title"]] = []
            return Reply({})
        tab, cells = path.removeprefix("values/").split(":append")[0].split("!")
        rows = self.tabs[tab]
        if method == "PUT":
            rows[:0] = body["values"]
        elif method == "POST":
            rows += body["values"]
        else:
            start = int("".join(ch for ch in cells.split(":")[0] if ch.isdigit()) or 1)
            return Reply({"values": [r[:1] for r in rows[start - 1:]]} if rows[start - 1:] else {})
        return Reply({})


class Reply:
    status_code = 200

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def json(self) -> dict[str, Any]:
        return self.data


def inbox(tmp_path: Path) -> Path:
    """Two readable photos and one corrupt file."""
    folder = tmp_path / "inbox"
    folder.mkdir()
    readable = [lab for lab in LABELS if lab["source"] == "synthetic_photo" and not lab["traps"]]
    corrupt = next(lab for lab in LABELS if lab["traps"] == ["corrupt"])
    for lab in (readable[0], readable[1], corrupt):
        shutil.copy(DATASET / "images" / lab["file"], folder / lab["file"])
    return folder


def test_a_second_run_adds_nothing(tmp_path: Path) -> None:
    folder, sheets = inbox(tmp_path), SheetsLedger(FakeSheets(), "sheet", sleep=lambda _: None)
    state = StateStore(tmp_path / "state.db")
    first = run_folder(folder, FakeModel(), SETTINGS, state, tmp_path / "results", sheets)
    second = run_folder(folder, FakeModel(), SETTINGS, state, tmp_path / "results", sheets)
    # Both photos get the same fake answer, so the second is caught as a duplicate.
    assert first.routes == {"posted": 1, "needs_review": 1, "dead_letter": 1}
    assert first.sheet_rows_written == {POSTED_TAB: 1, REVIEW_TAB: 2}
    assert second.skipped_already_processed == 3
    assert second.sheet_rows_written == {POSTED_TAB: 0, REVIEW_TAB: 0}


def test_a_crash_after_the_sheet_write_does_not_duplicate_rows(tmp_path: Path) -> None:
    folder, fake = inbox(tmp_path), FakeSheets()
    sheets = SheetsLedger(fake, "sheet", sleep=lambda _: None)
    run_folder(folder, FakeModel(), SETTINGS, StateStore(tmp_path / "a.db"), tmp_path / "r", sheets)
    # A fresh local state (as if it was lost) reprocesses everything; the Sheet keys hold.
    again = run_folder(folder, FakeModel(), SETTINGS, StateStore(tmp_path / "b.db"),
                       tmp_path / "r", sheets)
    assert again.sheet_rows_written == {POSTED_TAB: 0, REVIEW_TAB: 0}
    assert len(fake.tabs[POSTED_TAB]) == 2  # header + one row


def test_csv_is_written_without_a_sheet(tmp_path: Path) -> None:
    folder = inbox(tmp_path)
    report = run_folder(folder, FakeModel(), SETTINGS, StateStore(tmp_path / "s.db"),
                        tmp_path / "results")
    out = tmp_path / "results" / report.run_id
    with (out / "needs_review.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert {r["reasons"] for r in rows} == {"duplicate", "unreadable_file"}
    assert json.loads((out / "run.json").read_text())["cost_usd"] is not None


def test_files_whose_model_calls_fail_are_deferred_not_routed(tmp_path: Path) -> None:
    folder, state = inbox(tmp_path), StateStore(tmp_path / "s.db")
    report = run_folder(folder, FakeModel(fail=True), SETTINGS, state, tmp_path / "results")
    assert len(report.deferred) == 2  # the corrupt file needs no model and is dead-lettered
    assert report.routes["dead_letter"] == 1
    retry = run_folder(folder, FakeModel(), SETTINGS, state, tmp_path / "results")
    assert retry.skipped_already_processed == 1 and sum(retry.routes.values()) == 2
