"""Process every document of a split, in id order, as one inbox would, and save what happened.

Documents go through `pipeline.process` exactly as in a real run, with the duplicate keys of the
documents processed before them. Model replies are recorded under results/model-outputs/, so the
same run can be replayed and re-graded later with no model call.
"""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from receipt_extraction.checks import duplicate_key
from receipt_extraction.extractor import PROMPT_VERSION
from receipt_extraction.llm_client import ChatClient
from receipt_extraction.pipeline import Settings, process

DATASET_AS_OF = date(2026, 12, 25)  # "today" for the date checks, so a re-run grades the same


def load_labels(dataset: Path) -> dict[str, dict[str, Any]]:
    lines = (dataset / "labels.jsonl").read_text(encoding="utf-8").splitlines()
    return {lab["doc_id"]: lab for lab in map(json.loads, lines)}


def run_split(dataset: Path, split: str, client: ChatClient, model: str, two_pass: bool,
              out: Path, limit: int | None = None) -> list[dict[str, Any]]:
    labels = load_labels(dataset)
    doc_ids = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))[split][:limit]
    settings = Settings(model=model, two_pass=two_pass, today=DATASET_AS_OF)
    seen: set[str] = set()
    rows = []
    for doc_id in doc_ids:
        outcome = process(dataset / "images" / labels[doc_id]["file"], client, settings, seen)
        if outcome.receipt is not None and (key := duplicate_key(outcome.receipt)):
            seen.add(key)
        rows.append({
            "doc_id": doc_id, "route": outcome.route, "reasons": outcome.reasons,
            "fields": json.loads(outcome.receipt.model_dump_json()) if outcome.receipt else None,
            "sharpness": outcome.sharpness, "calls": sum(len(e.calls) for e in outcome.extractions),
            "prompt_tokens": outcome.prompt_tokens, "completion_tokens": outcome.completion_tokens,
            "latency_s": outcome.latency_s,
            "replayed": all(c.replayed for e in outcome.extractions for c in e.calls),
            "errors": [e.error for e in outcome.extractions if e.error],
        })
        print(f"{doc_id}: {outcome.route} {outcome.reasons}", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "outputs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (out / "run-config.json").write_text(json.dumps(
        {"split": split, "model": model, "two_pass": two_pass, "documents": len(rows),
         "today": DATASET_AS_OF.isoformat(), "prompt_version": PROMPT_VERSION,
         "code_commit": _commit()}, indent=2) + "\n", encoding="utf-8")
    return rows


def _commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git on PATH
                             capture_output=True, text=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None
