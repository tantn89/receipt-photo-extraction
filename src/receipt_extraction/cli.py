"""Command line: `receipts make-dataset`, and later `receipts run <folder>`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from receipt_extraction.datagen.make_dataset import make_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="receipts")
    sub = parser.add_subparsers(dest="command", required=True)
    ds = sub.add_parser("make-dataset", help="regenerate dataset/ from the seed")
    ds.add_argument("--out", type=Path, default=Path("dataset"))
    ds.add_argument("--labels-only", action="store_true", help="skip writing images")
    args = parser.parse_args(argv)
    if args.command == "make-dataset":
        labels = make_dataset(args.out, args.out / "sources" / "invoice-approval-workflow",
                              write_images=not args.labels_only)
        print(json.dumps({"documents": len(labels), "out": args.out.as_posix()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
