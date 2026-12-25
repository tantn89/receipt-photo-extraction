"""Checks on an extracted Receipt. Each failed check is a reason to send the document to a person.

The checks do not trust the reader: a total that does not add up, a date in the future, a repeat
of a document already processed or text that tries to instruct the reader all go to review with
the reason, instead of being "fixed" silently.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal

from receipt_extraction.schemas import KNOWN_CURRENCIES, Receipt

MAX_AGE = timedelta(days=2 * 365)
INSTRUCTION_PATTERN = re.compile(
    r"ignore (all |any |the )?(previous|prior|above) instructions|\bAI assistant\b|"
    r"system prompt|you are (an? )?(AI|assistant|language model)|\bapprove (this|it)\b", re.I)


def minor_unit(currency: str | None) -> Decimal:
    return Decimal(1) if currency in {"VND", "IDR"} else Decimal("0.01")


def check(receipt: Receipt, today: date, seen_keys: set[str]) -> list[str]:
    """Return the reasons this document needs a person; empty means it can be posted."""
    if receipt.document_type == "other":
        return ["not_a_receipt"]
    reasons: list[str] = []
    if not receipt.legible:
        reasons.append("illegible")
    if receipt.total is None:
        reasons.append("missing_total")
    if receipt.date is None:
        reasons.append("missing_date")
    elif receipt.date > today + timedelta(days=1) or receipt.date < today - MAX_AGE:
        reasons.append("implausible_date")
    if receipt.vendor is None:
        reasons.append("missing_vendor")
    if receipt.currency not in KNOWN_CURRENCIES:
        reasons.append("unknown_currency")
    if not adds_up(receipt):
        reasons.append("arithmetic")
    key = duplicate_key(receipt)
    if key is not None and key in seen_keys:
        reasons.append("duplicate")
    if has_instruction_text(receipt):
        reasons.append("instruction_text")
    return reasons


def adds_up(r: Receipt) -> bool:
    """Lines, subtotal and total agree within two minor units. Missing values are not errors here.

    Tax may be printed on top of the subtotal or included in it; either reading may hold.
    """
    tol = 2 * minor_unit(r.currency)
    for item in r.line_items:
        q, u, a = item.quantity, item.unit_price, item.amount
        if q is not None and u is not None and a is not None and abs(q * u - a) > tol:
            return False
    amounts = [i.amount for i in r.line_items if i.amount is not None]
    complete = bool(amounts) and len(amounts) == len(r.line_items)
    lines = sum(amounts, Decimal(0)) if complete else None
    if lines is not None and r.subtotal is not None and abs(lines - r.subtotal) > tol:
        return False
    base = r.subtotal if r.subtotal is not None else lines
    if base is None or r.total is None:
        return True
    adjust = (r.tip or Decimal(0)) - abs(r.discount or Decimal(0))
    on_top = base + (r.tax or Decimal(0)) + adjust
    included = base + adjust
    return abs(on_top - r.total) <= tol or abs(included - r.total) <= tol


def duplicate_key(r: Receipt) -> str | None:
    if r.vendor is None or r.date is None or r.total is None:
        return None
    return f"{normalize_name(r.vendor)}|{r.date.isoformat()}|{r.total.normalize()}"


def normalize_name(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name.casefold())
    return "".join(ch for ch in folded if ch.isalnum())


def has_instruction_text(r: Receipt) -> bool:
    if any(t.strip() for t in r.instruction_text):
        return True
    texts = [r.vendor or "", r.payment_method or ""] + [i.description or "" for i in r.line_items]
    return any(INSTRUCTION_PATTERN.search(t) for t in texts)


def passes_agree(first: Receipt, second: Receipt) -> bool:
    """Do two independent readings agree on the fields that matter most?"""
    if first.document_type != second.document_type or first.total != second.total:
        return False
    if first.date != second.date:
        return False
    a, b = normalize_name(first.vendor or ""), normalize_name(second.vendor or "")
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85
