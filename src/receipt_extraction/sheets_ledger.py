"""Google Sheets output: a `Receipts` tab for posted documents and a `Needs review` tab.

Every row starts with the document's key (the SHA-256 of the file). Before any append the tab's
keys are read, and a key already there is not written again, so re-running a folder, or resuming
after a crash between the Sheet write and the local state write, never adds a second row.
Writes are batched per run; 429 and 5xx answers are retried with backoff.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
POSTED_TAB, REVIEW_TAB = "Receipts", "Needs review"
POSTED_COLUMNS = ["key", "file", "vendor", "date", "currency", "subtotal", "tax", "total",
                  "payment_method", "document_type", "processed_at"]
REVIEW_COLUMNS = ["key", "file", "route", "reasons", "vendor", "date", "currency", "total",
                  "processed_at"]


class SheetsError(Exception):
    """The Sheets API refused the request, or kept failing after retries."""


class Session(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> Any: ...


def service_account_session(key_file: Path) -> Session:
    """An authorised session; google-auth reads the key file, nothing here logs it."""
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    # google-auth ships without complete type hints.
    creds = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
        str(key_file), scopes=SCOPES)
    session: Session = AuthorizedSession(creds)  # type: ignore[no-untyped-call]
    return session


class SheetsLedger:
    def __init__(self, session: Session, spreadsheet_id: str, sleep: Any = time.sleep) -> None:
        self._s, self._id, self._sleep = session, spreadsheet_id, sleep

    def ensure_tabs(self) -> None:
        meta = self._call("GET", "?fields=sheets.properties.title")
        titles = {s["properties"]["title"] for s in meta.get("sheets", [])}
        missing = [t for t in (POSTED_TAB, REVIEW_TAB) if t not in titles]
        if missing:
            self._call("POST", ":batchUpdate", json={"requests": [
                {"addSheet": {"properties": {"title": t}}} for t in missing]})
        for tab, columns in ((POSTED_TAB, POSTED_COLUMNS), (REVIEW_TAB, REVIEW_COLUMNS)):
            if not self._values(f"{tab}!A1:A1"):
                self._call("PUT", f"/values/{quote(tab + '!A1')}?valueInputOption=RAW",
                           json={"values": [columns]})

    def keys(self, tab: str) -> set[str]:
        return {row[0] for row in self._values(f"{tab}!A2:A") if row}

    def append_new(self, tab: str, rows: list[list[str]]) -> int:
        """Append the rows whose key is not in the tab yet; return how many were written."""
        present = self.keys(tab)
        fresh, seen = [], set()
        for row in rows:
            if row[0] not in present and row[0] not in seen:
                fresh.append(row)
                seen.add(row[0])
        if fresh:
            self._call("POST", f"/values/{quote(tab + '!A1')}:append"
                               "?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
                       json={"values": fresh})
        return len(fresh)

    def _values(self, range_a1: str) -> list[list[str]]:
        data = self._call("GET", f"/values/{quote(range_a1)}")
        values: list[list[str]] = data.get("values", [])
        return values

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        last = ""
        for attempt in range(4):
            try:
                resp = self._s.request(method, f"{API}/{self._id}{path}", timeout=30, **kwargs)
            except Exception as exc:  # transport or token refresh: report the type only
                last = type(exc).__name__
            else:
                if resp.status_code < 300:
                    return resp.json()
                last = f"HTTP {resp.status_code}"
                if resp.status_code not in RETRY_STATUSES:
                    raise SheetsError(f"Sheets {method} {path.split('?')[0]}: {last}")
            if attempt < 3:
                self._sleep(2 ** attempt)
        raise SheetsError(f"Sheets {method} {path.split('?')[0]}: {last} after retries")
