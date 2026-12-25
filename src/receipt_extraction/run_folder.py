"""`receipts run <folder>`: process new files, write CSV/JSONL and run.json, optionally a Sheet.

New means a file whose bytes were not processed before (state/receipts.db). Every processed file
ends in exactly one route; a file whose model calls keep failing is counted as deferred and is
tried again next run. CSV and JSONL are always written; the Sheet only when configured.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from receipt_extraction.llm_client import ChatClient, ModelUnavailableError
from receipt_extraction.pipeline import Outcome, Settings, file_hash, process
from receipt_extraction.prices import cost_usd
from receipt_extraction.sheets_ledger import (
    POSTED_COLUMNS,
    POSTED_TAB,
    REVIEW_COLUMNS,
    REVIEW_TAB,
    SheetsLedger,
)
from receipt_extraction.state import StateStore

SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}


@dataclass
class RunReport:
    run_id: str
    model: str
    routes: dict[str, int] = field(default_factory=lambda: {
        "posted": 0, "needs_review": 0, "dead_letter": 0})
    skipped_already_processed: int = 0
    deferred: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    sheet_rows_written: dict[str, int] = field(default_factory=dict)


def run_folder(folder: Path, client: ChatClient, settings: Settings, state: StateStore,
               results: Path, sheets: SheetsLedger | None = None) -> RunReport:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report = RunReport(run_id, settings.model)
    done: list[tuple[str, Outcome]] = []
    for path in sorted(p for p in folder.iterdir() if p.suffix.lower() in SUFFIXES):
        if state.seen(file_hash(path)):
            report.skipped_already_processed += 1
            continue
        try:
            outcome = process(path, client, settings, state.duplicate_keys())
        except ModelUnavailableError:
            report.deferred.append(path.name)
            continue
        state.save(path.name, outcome, settings.model)
        report.routes[outcome.route] += 1
        report.prompt_tokens += outcome.prompt_tokens
        report.completion_tokens += outcome.completion_tokens
        done.append((path.name, outcome))
    out = results / run_id
    posted = [_posted_row(name, o, run_id) for name, o in done if o.route == "posted"]
    review = [_review_row(name, o, run_id) for name, o in done if o.route != "posted"]
    _write_csv(out / "posted.csv", POSTED_COLUMNS, posted)
    _write_csv(out / "needs_review.csv", REVIEW_COLUMNS, review)
    (out / "documents.jsonl").write_text("".join(
        json.dumps({"file": n, "route": o.route, "reasons": o.reasons,
                    "fields": json.loads(o.receipt.model_dump_json()) if o.receipt else None},
                   ensure_ascii=False) + "\n" for n, o in done), encoding="utf-8")
    if sheets is not None:
        sheets.ensure_tabs()
        report.sheet_rows_written = {POSTED_TAB: sheets.append_new(POSTED_TAB, posted),
                                     REVIEW_TAB: sheets.append_new(REVIEW_TAB, review)}
    summary: dict[str, Any] = report.__dict__ | {
        "cost_usd": cost_usd(settings.model, report.prompt_tokens, report.completion_tokens)}
    (out / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return report


def _posted_row(name: str, o: Outcome, run_id: str) -> list[str]:
    r = o.receipt
    assert r is not None
    return [o.file_hash, name, r.vendor or "", r.date.isoformat() if r.date else "",
            r.currency or "", _s(r.subtotal), _s(r.tax), _s(r.total), r.payment_method or "",
            r.document_type, run_id]


def _review_row(name: str, o: Outcome, run_id: str) -> list[str]:
    r = o.receipt
    return [o.file_hash, name, o.route, "; ".join(o.reasons),
            (r.vendor or "") if r else "", r.date.isoformat() if r and r.date else "",
            (r.currency or "") if r else "", _s(r.total) if r else "", run_id]


def _s(value: object) -> str:
    return "" if value is None else str(value)


def _write_csv(path: Path, columns: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        writer.writerows(rows)
