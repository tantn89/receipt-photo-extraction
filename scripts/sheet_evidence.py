"""Read the live Sheet back and save what it holds, as evidence for the README.

    uv run python scripts/sheet_evidence.py results/live-sheet/sheet-readback.json

Needs GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE, like `receipts run`. Saves the row
counts, whether any key appears twice, and the rows themselves (synthetic data only).
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from receipt_extraction.sheets_ledger import (
    POSTED_TAB,
    REVIEW_TAB,
    SheetsLedger,
    service_account_session,
)


def main(out: str) -> int:
    ledger = SheetsLedger(service_account_session(Path(os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"])),
                          os.environ["GOOGLE_SHEET_ID"])
    evidence: dict[str, object] = {"read_at": datetime.now(UTC).isoformat(timespec="seconds")}
    for tab in (POSTED_TAB, REVIEW_TAB):
        rows = ledger._values(f"{tab}!A1:K")
        keys = Counter(r[0] for r in rows[1:] if r)
        evidence[tab] = {"header": rows[0] if rows else [], "data_rows": len(rows) - 1,
                         "keys_written_twice": sum(1 for n in keys.values() if n > 1),
                         "rows": [r[1:] for r in rows[1:]]}  # the key column is the file hash
    Path(out).write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    print(json.dumps({tab: {k: v for k, v in evidence[tab].items() if k != "rows"}  # type: ignore[union-attr]
                      for tab in (POSTED_TAB, REVIEW_TAB)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
