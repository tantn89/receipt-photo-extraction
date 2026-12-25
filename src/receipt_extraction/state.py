"""SQLite state: one row per processed file, keyed by the hash of its bytes.

The same photo dropped in twice is processed once. The duplicate keys of every processed document
(posted or in review) are what the duplicate check compares against, so a second photo of a
receipt already in review is still caught.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from receipt_extraction.checks import duplicate_key
from receipt_extraction.pipeline import Outcome

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    file_hash TEXT PRIMARY KEY,
    file_name TEXT NOT NULL,
    route TEXT NOT NULL,
    reasons TEXT NOT NULL,
    fields TEXT,
    duplicate_key TEXT,
    model TEXT,
    prompt_tokens INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    latency_s REAL NOT NULL,
    processed_at TEXT NOT NULL
);
"""


class StateStore:
    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(path))
        self.con.executescript(SCHEMA)

    def close(self) -> None:
        self.con.close()

    def seen(self, file_hash: str) -> bool:
        row = self.con.execute("SELECT 1 FROM documents WHERE file_hash = ?", (file_hash,))
        return row.fetchone() is not None

    def duplicate_keys(self) -> set[str]:
        rows = self.con.execute(
            "SELECT duplicate_key FROM documents WHERE duplicate_key IS NOT NULL")
        return {r[0] for r in rows}

    def save(self, file_name: str, outcome: Outcome, model: str) -> None:
        receipt = outcome.receipt
        with self.con:
            self.con.execute(
                "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (outcome.file_hash, file_name, outcome.route, json.dumps(outcome.reasons),
                 receipt.model_dump_json() if receipt else None,
                 duplicate_key(receipt) if receipt else None,
                 model if outcome.extractions else None, outcome.prompt_tokens,
                 outcome.completion_tokens, outcome.latency_s,
                 datetime.now(UTC).isoformat(timespec="seconds")))
