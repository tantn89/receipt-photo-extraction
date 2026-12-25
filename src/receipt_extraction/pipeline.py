"""One document from file to route: posted, needs_review (with reasons) or dead_letter.

Order matters for cost: a file that cannot be opened, or a photo too blurred to read, is routed
before any model call. Model calls that keep failing raise ModelUnavailableError: the document
is then left unrouted for the next run instead of being guessed at.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from receipt_extraction import checks
from receipt_extraction.extractor import Extraction, extract
from receipt_extraction.llm_client import ChatClient
from receipt_extraction.preprocess import (
    Prepared,
    UnreadableFileError,
    jpeg_bytes,
    load,
    second_look,
)
from receipt_extraction.schemas import Receipt


@dataclass(frozen=True)
class Settings:
    model: str = "gpt-4.1-mini"
    two_pass: bool = False  # a second reading of a different rendering; disagreement -> review
    today: date = field(default_factory=date.today)


@dataclass
class Outcome:
    file_hash: str
    route: str  # "posted" | "needs_review" | "dead_letter"
    reasons: list[str]
    receipt: Receipt | None = None
    sharpness: float | None = None
    extractions: list[Extraction] = field(default_factory=list)

    @property
    def prompt_tokens(self) -> int:
        return sum(e.prompt_tokens for e in self.extractions)

    @property
    def completion_tokens(self) -> int:
        return sum(e.completion_tokens for e in self.extractions)

    @property
    def latency_s(self) -> float:
        return round(sum(e.latency_s for e in self.extractions), 2)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def process(path: Path, client: ChatClient, settings: Settings, seen_keys: set[str]) -> Outcome:
    digest = file_hash(path)
    try:
        prepared: Prepared = load(path)
    except UnreadableFileError:
        return Outcome(digest, "dead_letter", ["unreadable_file"])
    outcome = Outcome(digest, "needs_review", [], sharpness=prepared.quality.sharpness)
    if prepared.quality.problems():
        outcome.reasons = ["image_quality"]
        return outcome
    first = extract(client, settings.model, jpeg_bytes(prepared.image))
    outcome.extractions.append(first)
    if first.receipt is None:
        outcome.reasons = ["could_not_extract"]
        return outcome
    outcome.receipt = first.receipt
    reasons = checks.check(first.receipt, settings.today, seen_keys)
    if settings.two_pass and first.receipt.document_type != "other":
        second = extract(client, settings.model, jpeg_bytes(second_look(prepared.image)))
        outcome.extractions.append(second)
        if second.receipt is None or not checks.passes_agree(first.receipt, second.receipt):
            reasons.append("passes_disagree")
    if prepared.pages > 1:
        reasons.append("multi_page")  # only the first page is read
    outcome.reasons = reasons
    outcome.route = "needs_review" if reasons else "posted"
    return outcome
