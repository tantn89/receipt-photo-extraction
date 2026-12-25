"""Pipeline routing with a fake model, the HTTP client's retries, record/replay and the state."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from receipt_extraction.llm_client import (
    HttpChatClient,
    ModelReply,
    ModelUnavailableError,
    NotRecordedError,
    RecordingClient,
)
from receipt_extraction.pipeline import Outcome, Settings, process
from receipt_extraction.preprocess import UnreadableFileError, load
from receipt_extraction.state import StateStore

DATASET = Path(__file__).parent.parent / "dataset"
LABELS = {json.loads(line)["doc_id"]: json.loads(line)
          for line in (DATASET / "labels.jsonl").read_text(encoding="utf-8").splitlines()}
SETTINGS = Settings(today=date(2026, 12, 25))
GOOD = {"document_type": "receipt", "legible": True, "vendor": "Shop", "date": "2026-08-23",
        "currency": "USD", "line_items": [], "subtotal": "10.00", "tax": "0.80",
        "discount": None, "tip": None, "total": "10.80", "payment_method": "Cash",
        "instruction_text": []}


class FakeModel:
    def __init__(self, *answers: str) -> None:
        self.answers, self.calls = list(answers), 0

    def complete(self, model: str, messages: list[dict[str, Any]],
                 response_format: dict[str, Any] | None = None) -> ModelReply:
        self.calls += 1
        return ModelReply(model, self.answers.pop(0), 1000, 50, 1.0)


def image_of(trap: str | None) -> Path:
    doc = next(d for d in LABELS.values() if d["source"] == "synthetic_photo"
               and d["traps"] == ([trap] if trap else []))
    return DATASET / "images" / doc["file"]


def test_a_corrupt_file_is_dead_lettered_without_a_model_call() -> None:
    model = FakeModel()
    out = process(image_of("corrupt"), model, SETTINGS, set())
    assert (out.route, out.reasons, model.calls) == ("dead_letter", ["unreadable_file"], 0)


def test_a_blurred_photo_goes_to_a_person_without_a_model_call() -> None:
    model = FakeModel()
    out = process(image_of("unreadable"), model, SETTINGS, set())
    assert (out.route, out.reasons, model.calls) == ("needs_review", ["image_quality"], 0)


def test_every_readable_photo_passes_the_quality_gate() -> None:
    for lab in LABELS.values():
        if lab["traps"] not in (["unreadable"], ["corrupt"]):
            assert not load(DATASET / "images" / lab["file"]).quality.problems(), lab["doc_id"]


def test_a_good_reading_is_posted() -> None:
    out = process(image_of(None), FakeModel(json.dumps(GOOD)), SETTINGS, set())
    assert (out.route, out.reasons) == ("posted", [])


def test_bad_json_gets_one_repair_and_then_goes_to_a_person() -> None:
    model = FakeModel("not json", '{"document_type": "receipt"')
    out = process(image_of(None), model, SETTINGS, set())
    assert (out.route, out.reasons, model.calls) == ("needs_review", ["could_not_extract"], 2)


def test_a_repaired_answer_is_used() -> None:
    model = FakeModel("{}", json.dumps(GOOD))
    assert process(image_of(None), model, SETTINGS, set()).route == "posted"


def test_two_readings_that_disagree_go_to_a_person() -> None:
    second = json.dumps(GOOD | {"total": "18.00", "subtotal": "17.20"})
    out = process(image_of(None), FakeModel(json.dumps(GOOD), second),
                  Settings(two_pass=True, today=date(2026, 12, 25)), set())
    assert out.reasons == ["passes_disagree"]


def test_the_client_retries_server_errors_then_succeeds() -> None:
    replies = iter([httpx.Response(503), httpx.Response(200, json={
        "choices": [{"message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3}})])
    client = HttpChatClient("http://x.test/v1", "t", sleep=lambda _: None)
    client._http = httpx.Client(transport=httpx.MockTransport(lambda r: next(replies)))
    assert client.complete("m", []).prompt_tokens == 7


def test_the_client_does_not_retry_a_bad_request() -> None:
    client = HttpChatClient("http://x.test/v1", "t", sleep=lambda _: None)
    client._http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400)))
    with pytest.raises(ModelUnavailableError, match="HTTP 400"):
        client.complete("m", [])


def test_record_then_replay_with_no_network(tmp_path: Path) -> None:
    live = RecordingClient(tmp_path, FakeModel("{}"))
    live.complete("m", [{"role": "user", "content": "x"}])
    replay = RecordingClient(tmp_path)
    assert replay.complete("m", [{"role": "user", "content": "x"}]).replayed
    with pytest.raises(NotRecordedError):
        replay.complete("m", [{"role": "user", "content": "other"}])


def test_the_same_file_is_processed_once(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    out = Outcome("abc", "posted", [])
    store.save("a.jpg", out, "m")
    assert store.seen("abc") and not store.seen("def")


def test_a_pdf_page_is_opened_and_a_broken_pdf_is_refused(tmp_path: Path) -> None:
    pdf = next((DATASET / "sources" / "invoice-approval-workflow").glob("*.pdf"))
    assert load(pdf).pages == 1
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 truncated")
    with pytest.raises(UnreadableFileError):
        load(broken)
