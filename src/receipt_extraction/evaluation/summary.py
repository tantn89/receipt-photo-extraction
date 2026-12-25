"""Write results/eval-test/summary.md from the graded runs: one table, every number from a file.

    uv run python -m receipt_extraction.evaluation.summary results/eval-test

Each run folder holds outputs.jsonl, run-config.json and metrics.json (from `receipts grade`).
Run-to-run stability compares a run with its "-repeat" twin document by document.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from receipt_extraction.prices import PRICES, cost_usd


def _load(run: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    rows = [json.loads(line) for line in
            (run / "outputs.jsonl").read_text(encoding="utf-8").splitlines()]
    return (json.loads((run / "run-config.json").read_text(encoding="utf-8")),
            json.loads((run / "metrics.json").read_text(encoding="utf-8")), rows)


def stability(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> dict[str, int]:
    by_id = {r["doc_id"]: r for r in b}
    same_route = sum(r["route"] == by_id[r["doc_id"]]["route"] for r in a)
    same_fields = sum(r["fields"] == by_id[r["doc_id"]]["fields"] for r in a)
    return {"documents": len(a), "same_route": same_route, "same_fields": same_fields}


def _pct(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:.1%}"


def render(folder: Path) -> str:
    runs = sorted(p for p in folder.iterdir() if (p / "metrics.json").exists())
    lines = [
        "# Held-out test split",
        "",
        "Every number is read from the run folders next to this file (`metrics.json`, from "
        "`receipts grade`). Costs use the prices in `src/receipt_extraction/prices.py`; a dash "
        "means no verified price.",
        "",
        "| Run | Fully correct | Routing precision | Routing recall | Model calls "
        "| Tokens in / out per doc | Cost per doc | p50 / p95 latency |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    loaded = {run.name: _load(run) for run in runs}
    for name, (config, m, rows) in loaded.items():
        docs = len(rows)
        tin, tout = m["tokens"]["prompt"], m["tokens"]["completion"]
        cost = cost_usd(config["model"], tin, tout)
        fc, rt = m["fully_correct"], m["routing"]
        lines.append(
            f"| [{name}]({name}/metrics.json) | {fc['correct']}/{fc['of']} ({_pct(fc['rate'])}) "
            f"| {_pct(rt['precision'])} | {_pct(rt['recall'])} | {m['tokens']['model_calls']} "
            f"| {tin // docs:,} / {tout // docs:,} "
            f"| {'-' if cost is None else f'${cost / docs:.5f}'} "
            f"| {m['latency_s']['p50']} / {m['latency_s']['p95']} s |")
    lines += ["", "## Fields and sources", ""]
    for name, (_, m, _) in loaded.items():
        fields = ", ".join(f"{f} {v['correct']}/{v['checked']}" for f, v in m["per_field"].items())
        groups = ", ".join(f"{g} {v['fully_correct']}/{v['documents']}"
                           for g, v in m["by_group"].items())
        traps = ", ".join(f"{t} {v['sent_to_person']}/{v['documents']}"
                          for t, v in m["traps"].items())
        lines += [f"**{name}**", "", f"- Fields: {fields}.",
                  f"- Fully correct by source: {groups}.",
                  f"- Traps sent to a person: {traps}.", ""]
    for name in loaded:
        twin = f"{name}-repeat"
        if twin in loaded:
            s = stability(loaded[name][2], loaded[twin][2])
            lines += [f"Run-to-run ({name} vs {twin}, fresh model calls both times): "
                      f"{s['same_route']}/{s['documents']} documents got the same route and "
                      f"{s['same_fields']}/{s['documents']} identical fields.", ""]
    lines += ["Prices: " + "; ".join(f"{k}: ${v[0]} / ${v[1]} per 1M tokens ({v[2]})"
                                     for k, v in PRICES.items()) + ".", ""]
    return "\n".join(lines)


def main(folder: str) -> int:
    path = Path(folder)
    (path / "summary.md").write_text(render(path), encoding="utf-8")
    print((path / "summary.md").as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
