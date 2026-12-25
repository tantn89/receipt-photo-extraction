"""Command line.

    receipts run <folder>                  process new photos/PDFs; CSV always, Sheet if configured
    receipts make-dataset                  regenerate dataset/ from the seed
    receipts eval-split --split dev ...    run a dataset split through the pipeline
    receipts grade --run out/<run>         grade a saved run against the labels (no model call)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from receipt_extraction.datagen.make_dataset import make_dataset
from receipt_extraction.evaluation.grade import grade
from receipt_extraction.evaluation.run_split import load_labels, run_split
from receipt_extraction.llm_client import HttpChatClient, RecordingClient
from receipt_extraction.pipeline import Settings
from receipt_extraction.run_folder import run_folder
from receipt_extraction.state import StateStore

MODEL_OUTPUTS = Path("results/model-outputs")  # dataset replies, committed as evidence
RUN_REPLIES = Path("state/model-replies")  # replies about your own files: git-ignored with state/


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="receipts")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="process the new files of a folder")
    run.add_argument("folder", type=Path)
    run.add_argument("--model", default="gpt-4.1-mini")
    run.add_argument("--two-pass", action="store_true")
    run.add_argument("--state", type=Path, default=Path("state/receipts.db"))
    run.add_argument("--results", type=Path, default=Path("out/runs"))
    run.add_argument("--store", type=Path, default=RUN_REPLIES,
                     help="where model replies are recorded (they hold the extracted data)")
    ds = sub.add_parser("make-dataset", help="regenerate dataset/ from the seed")
    ds.add_argument("--out", type=Path, default=Path("dataset"))
    ds.add_argument("--labels-only", action="store_true", help="skip writing images")
    ev = sub.add_parser("eval-split", help="run a dataset split through the pipeline")
    ev.add_argument("--split", choices=["dev", "test"], required=True)
    ev.add_argument("--model", default="gpt-4.1-mini")
    ev.add_argument("--two-pass", action="store_true")
    ev.add_argument("--out", type=Path, required=True)
    ev.add_argument("--limit", type=int, default=None)
    ev.add_argument("--store", type=Path, default=MODEL_OUTPUTS,
                    help="where model replies are recorded; a new folder forces fresh calls")
    ev.add_argument("--replay-only", action="store_true",
                    help="use recorded model replies only; fail on anything not recorded")
    gr = sub.add_parser("grade", help="grade a saved run against the labels")
    gr.add_argument("--run", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        return _run(args)
    if args.command == "make-dataset":
        labels = make_dataset(args.out, args.out / "sources" / "invoice-approval-workflow",
                              write_images=not args.labels_only)
        print(json.dumps({"documents": len(labels), "out": args.out.as_posix()}))
    elif args.command == "eval-split":
        inner = None if args.replay_only else HttpChatClient()
        client = RecordingClient(args.store, inner)
        rows = run_split(Path("dataset"), args.split, client, args.model, args.two_pass,
                         args.out, args.limit)
        print(json.dumps({"documents": len(rows), "out": args.out.as_posix()}))
    elif args.command == "grade":
        rows = [json.loads(line) for line in
                (args.run / "outputs.jsonl").read_text(encoding="utf-8").splitlines()]
        metrics = grade(load_labels(Path("dataset")), rows)
        (args.run / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n",
                                               encoding="utf-8")
        print(json.dumps({k: metrics[k] for k in ("fully_correct", "routing", "latency_s")}))
    return 0


def _run(args: argparse.Namespace) -> int:
    """Google Sheets is used when GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE are set."""
    sheets = None
    sheet_id, key_file = os.environ.get("GOOGLE_SHEET_ID"), os.environ.get(
        "GOOGLE_SERVICE_ACCOUNT_FILE")
    if sheet_id and key_file:
        from receipt_extraction.sheets_ledger import SheetsLedger, service_account_session
        sheets = SheetsLedger(service_account_session(Path(key_file)), sheet_id)
    state = StateStore(args.state)
    try:
        report = run_folder(args.folder, RecordingClient(args.store, HttpChatClient()),
                            Settings(model=args.model, two_pass=args.two_pass), state,
                            args.results, sheets)
    finally:
        state.close()
    print(json.dumps(report.__dict__))
    if report.deferred:
        print(f"{len(report.deferred)} files deferred (model unavailable); run again later",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
