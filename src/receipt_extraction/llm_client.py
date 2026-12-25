"""Calls to an OpenAI-compatible chat endpoint, with retries and a record/replay store.

Every reply is stored under a key made from the full request (model, messages including the image,
response format). Replaying the store gives the same answers with no network and no cost, which
is what the tests and the offline re-grade use. The default endpoint is a local guard proxy, so
this code only ever holds a local token, never a provider key.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:18431/v1"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class ModelUnavailableError(Exception):
    """The endpoint kept failing; the document is left for the next run, not routed."""


class NotRecordedError(Exception):
    """Replay-only mode and this exact request was never recorded."""


@dataclass(frozen=True)
class ModelReply:
    model: str
    content: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float
    replayed: bool = False


class ChatClient(Protocol):
    def complete(self, model: str, messages: list[dict[str, Any]],
                 response_format: dict[str, Any] | None = None) -> ModelReply: ...


class HttpChatClient:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 timeout_s: float = 180.0, max_retries: int = 3,
                 sleep: Any = time.sleep) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        token = token or os.environ.get("LLM_API_TOKEN") or _token_file()
        if not token:
            raise RuntimeError("no LLM token: set LLM_API_TOKEN or LLM_API_TOKEN_FILE")
        self._http = httpx.Client(timeout=timeout_s,
                                  headers={"Authorization": f"Bearer {token}"})
        self.max_retries, self.sleep = max_retries, sleep

    def complete(self, model: str, messages: list[dict[str, Any]],
                 response_format: dict[str, Any] | None = None) -> ModelReply:
        body: dict[str, Any] = {"model": model, "temperature": 0, "messages": messages}
        if response_format is not None:
            body["response_format"] = response_format
        last = ""
        for attempt in range(self.max_retries + 1):
            started = time.monotonic()
            try:
                response = self._http.post(f"{self.base_url}/chat/completions", json=body)
            except httpx.TransportError as exc:
                last = type(exc).__name__
            else:
                if response.status_code == 200:
                    data = response.json()
                    usage = data.get("usage") or {}
                    return ModelReply(model, data["choices"][0]["message"]["content"] or "",
                                      int(usage.get("prompt_tokens") or 0),
                                      int(usage.get("completion_tokens") or 0),
                                      round(time.monotonic() - started, 2))
                last = f"HTTP {response.status_code}"
                if response.status_code not in RETRY_STATUSES:
                    raise ModelUnavailableError(f"{model}: {last}: {response.text[:200]}")
            if attempt < self.max_retries:
                self.sleep(2 ** attempt)
        raise ModelUnavailableError(f"{model}: {last} after {self.max_retries + 1} attempts")


class RecordingClient:
    """Answer from the store when the exact request was seen before; otherwise ask and store.

    With `inner=None` it is replay-only: an unseen request raises NotRecordedError.
    """

    def __init__(self, store: Path, inner: ChatClient | None = None) -> None:
        self.store, self.inner = store, inner

    def complete(self, model: str, messages: list[dict[str, Any]],
                 response_format: dict[str, Any] | None = None) -> ModelReply:
        key = request_key(model, messages, response_format)
        path = self.store / model / f"{key}.json"
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            return ModelReply(**saved["reply"], replayed=True)
        if self.inner is None:
            raise NotRecordedError(f"{model}: request {key[:12]} was not recorded")
        reply = self.inner.complete(model, messages, response_format)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = asdict(reply)
        record.pop("replayed")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"key": key, "reply": record}, indent=1, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(path)
        return reply


def request_key(model: str, messages: list[dict[str, Any]],
                response_format: dict[str, Any] | None) -> str:
    blob = json.dumps({"model": model, "messages": messages, "response_format": response_format},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _token_file() -> str | None:
    path = os.environ.get("LLM_API_TOKEN_FILE")
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8").strip() or None
    return None
