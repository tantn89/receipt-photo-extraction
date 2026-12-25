"""Grade saved outputs against the labels. No model call: change a rule, re-grade for free.

Field rules: money and dates exact (they are printed, so there is one right answer), currency
exact, vendor and payment method compared after case and punctuation are dropped, line items right
when the count and the set of amounts match. document_type is graded as "a receipt or invoice"
versus "not a receipt", the distinction the routing uses. Routing: positive = sent to a person
(needs_review or dead_letter); CORD documents have no expected route and are left out of it.
"""

from __future__ import annotations

import difflib
import statistics
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from receipt_extraction.checks import normalize_name

TEXT_FIELDS = {"vendor", "payment_method"}
MONEY_FIELDS = {"subtotal", "tax", "total"}


def field_correct(name: str, expected: Any, got: Any) -> bool:
    if name == "document_type":
        return bool((expected == "other") == (got == "other"))
    if name == "line_items":
        got = got or []
        want = sorted(str(_money(i["amount"])) for i in expected)
        have = sorted(str(_money(i.get("amount"))) for i in got)
        return len(expected) == len(got) and want == have
    if expected is None or got is None:
        return expected is None and got is None
    if name in MONEY_FIELDS:
        return _money(expected) == _money(got)
    if name in TEXT_FIELDS:
        a, b = normalize_name(str(expected)), normalize_name(str(got))
        return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.9
    return str(expected) == str(got)


def grade(labels: dict[str, dict[str, Any]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    per_field: dict[str, Counter[str]] = defaultdict(Counter)
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    confusion: Counter[str] = Counter()
    traps: dict[str, Counter[str]] = defaultdict(Counter)
    mistakes = []
    for row in rows:
        lab = labels[row["doc_id"]]
        got = row["fields"] or {}
        wrong = [f for f in lab["scored_fields"]
                 if not field_correct(f, lab["fields"].get(f), got.get(f))]
        for f in lab["scored_fields"]:
            per_field[f]["checked"] += 1
            per_field[f]["correct"] += f not in wrong
        group = _group(lab)
        if len(lab["scored_fields"]) > 1:
            groups[group]["documents"] += 1
            groups[group]["fully_correct"] += not wrong
        if wrong:
            mistakes.append({"doc_id": row["doc_id"], "fields": wrong})
        if lab["expected_route"] is not None:
            want, sent = lab["expected_route"] != "posted", row["route"] != "posted"
            confusion[("t" if want == sent else "f") + ("p" if sent else "n")] += 1
            for trap in lab["traps"]:
                traps[trap]["documents"] += 1
                traps[trap]["sent_to_person"] += sent
                right = set(lab["expected_reasons"]) & set(row["reasons"])
                traps[trap]["right_reason"] += bool(right)
            if want != sent:
                mistakes.append({"doc_id": row["doc_id"], "route": row["route"],
                                 "reasons": row["reasons"], "expected": lab["expected_route"]})
    scored_docs = sum(g["documents"] for g in groups.values())
    fully = sum(g["fully_correct"] for g in groups.values())
    latencies = [r["latency_s"] for r in rows if r["calls"]]
    tp, fp, fn = confusion["tp"], confusion["fp"], confusion["fn"]
    return {
        "documents": len(rows),
        "fully_correct": {"correct": fully, "of": scored_docs, "rate": _rate(fully, scored_docs)},
        "per_field": {f: {**c, "rate": _rate(c["correct"], c["checked"])}
                      for f, c in sorted(per_field.items())},
        "by_group": {g: {**c, "rate": _rate(c["fully_correct"], c["documents"])}
                     for g, c in sorted(groups.items())},
        "routing": {"tp": tp, "fp": fp, "fn": fn, "tn": confusion["tn"],
                    "precision": _rate(tp, tp + fp), "recall": _rate(tp, tp + fn)},
        "traps": {t: dict(c) for t, c in sorted(traps.items())},
        "tokens": {"prompt": sum(r["prompt_tokens"] for r in rows),
                   "completion": sum(r["completion_tokens"] for r in rows),
                   "model_calls": sum(r["calls"] for r in rows)},
        "latency_s": {"p50": _pct(latencies, 50), "p95": _pct(latencies, 95)},
        "mistakes": mistakes,
    }


def _group(lab: dict[str, Any]) -> str:
    if lab["source"] == "synthetic_photo":
        return f"synthetic_photo/severity-{lab['severity']}"
    return str(lab["source"])


def _money(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)).normalize() if value is not None else None
    except InvalidOperation:
        return None


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _pct(values: list[float], pct: int) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return round(statistics.quantiles(values, n=100, method="inclusive")[pct - 1], 2)
