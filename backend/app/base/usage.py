"""Token accounting. Every request to the model becomes one row in ``model_calls``, tagged with the
kind of work that made it and with the run it belongs to, so a task's cost is the sum of its rows.
A run also carries its totals: they are kept in memory while it runs and written onto it when it ends."""

from __future__ import annotations

import contextvars
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.base.llm.base import BaseLLM, LLMResponse
from app.base.utils import utcnow
from app.models import ModelCall

if TYPE_CHECKING:
    from app.models import Run

logger = logging.getLogger(__name__)

RETRY_S = 0.5


def token_counts(usage: dict[str, Any] | None) -> tuple[int, int, int]:
    """``(prompt, completion, total)`` as the provider reported them. OpenAI-compatible servers name the
    first two ``prompt_tokens`` and ``completion_tokens``; Anthropic's ``input_tokens`` is read as well."""
    usage = usage or {}
    prompt = _first(usage, "prompt_tokens", "input_tokens")
    completion = _first(usage, "completion_tokens", "output_tokens")
    return prompt, completion, _first(usage, "total_tokens") or prompt + completion


def _first(usage: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return 0


@dataclass
class TokenCount:
    """Running totals of one run. Batches of per-item analysis return on separate threads, so adding holds a lock."""

    prompt: int = 0
    completion: int = 0
    total: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, prompt: int, completion: int, total: int) -> None:
        with self._lock:
            self.prompt += prompt
            self.completion += completion
            self.total += total


@dataclass(frozen=True)
class UsageScope:
    """What the model calls made inside it are for: the kind of work and, within a run, that run's totals."""

    kind: str
    run_id: str | None = None
    tally: TokenCount | None = None


# Thread-local by nature: a run, a request and each analysis thread see the scope they entered themselves.
_current: contextvars.ContextVar[UsageScope | None] = contextvars.ContextVar("usage_scope", default=None)


class RecordingLLM(BaseLLM):
    """A model client that books every response. Services hold this wrapper rather than the client, so a
    call is recorded wherever it is made; the scope current at the call says what it was for."""

    def __init__(self, client: BaseLLM, ledger: UsageLedger):
        self.client = client
        self.ledger = ledger

    @property
    def is_demo(self) -> bool:
        return self.client.is_demo

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> LLMResponse:
        started = time.monotonic()
        response = self.client.chat(
            messages,
            tools=tools,
            json_mode=json_mode,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        self.ledger.record(response, latency_ms=int((time.monotonic() - started) * 1000), scope=_current.get())
        return response

    def describe(self) -> dict[str, Any]:
        return self.client.describe()

    def close(self) -> None:
        self.client.close()

    def __getattr__(self, name: str) -> Any:
        # ``check`` and ``list_models`` belong to the real client; a scripted double in the tests brings its own.
        client = self.__dict__.get("client")
        if client is None:
            raise AttributeError(name)
        return getattr(client, name)


class UsageLedger:
    """Writes the ``model_calls`` rows from a thread of its own.

    A model call can return on a thread that must not wait for the database: while a run waits for its
    batches of per-item analysis, the run's session holds the database's write lock. So ``record`` only
    queues the row, and the writer thread retries for as long as the lock is taken.
    """

    def __init__(self, sessions: Callable[[], Session]):
        self._sessions = sessions
        self._queue: queue.SimpleQueue[ModelCall | None] = queue.SimpleQueue()
        # One lock for the counters, the tallies and the writer's start: ``record`` and ``close`` then
        # hand rows to the writer in the order they happened.
        self._state = threading.Condition()
        self._submitted = 0
        self._written = 0
        self._tallies: dict[str, TokenCount] = {}
        self._thread: threading.Thread | None = None
        self._closed = False

    def wrap(self, llm: BaseLLM, analysis_llm: BaseLLM) -> tuple[BaseLLM, BaseLLM]:
        """Put the recording wrapper on both clients, keeping one object when they are the same client."""
        main = RecordingLLM(llm, self)
        return main, main if analysis_llm is llm else RecordingLLM(analysis_llm, self)

    @contextmanager
    def scope(self, kind: str, run_id: str | None = None) -> Iterator[None]:
        """The model calls made inside belong to ``kind`` of work and, given ``run_id``, to that run's totals.

        A scope opened without a run inside one that has a run belongs to that run too: a document import
        (``import``) reads through ``analysis`` calls that name no run, and its tokens are still its own."""
        outer = _current.get()
        if run_id is None and outer is not None:
            run_id = outer.run_id
        scope = UsageScope(kind, run_id, self._tally(run_id) if run_id else None)
        token = _current.set(scope)
        try:
            yield
        finally:
            _current.reset(token)

    def settle(self, run: Run) -> None:
        """Write onto the run what its model calls used. Called wherever a run ends, so one that failed or
        was cancelled is still charged for what it spent."""
        with self._state:
            tally = self._tallies.pop(run.id, None)
        if tally is not None:
            run.prompt_tokens, run.completion_tokens, run.total_tokens = tally.prompt, tally.completion, tally.total

    def settle_more(self, run: Run) -> None:
        """The same for work done on a run after it ended, such as an article written into an old issue: what was
        used since is added onto the run's totals instead of replacing them."""
        with self._state:
            tally = self._tallies.pop(run.id, None)
        if tally is not None:
            run.prompt_tokens += tally.prompt
            run.completion_tokens += tally.completion
            run.total_tokens += tally.total

    def record(self, response: LLMResponse, *, latency_ms: int, scope: UsageScope | None) -> None:
        prompt, completion, total = token_counts(response.usage)
        if scope is not None and scope.tally is not None:
            scope.tally.add(prompt, completion, total)
        row = ModelCall(
            kind=scope.kind if scope is not None else "other",
            run_id=scope.run_id if scope is not None else None,
            model=response.model or "",
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            latency_ms=latency_ms,
            created_at=utcnow(),
        )
        with self._state:
            if self._closed:
                return
            self._submitted += 1
            self._queue.put(row)
            if self._thread is None:
                self._thread = threading.Thread(target=self._write_queued, name="hub-usage", daemon=True)
                self._thread.start()

    def flush(self, timeout: float = 10.0) -> bool:
        """Wait until every row recorded before this call is in the database."""
        with self._state:
            return self._state.wait_for(lambda: self._written >= self._submitted, timeout)

    def close(self, timeout: float = 5.0) -> None:
        """Stop after writing what was queued. Rows recorded later are dropped."""
        with self._state:
            self._closed = True
            self._queue.put(None)
            thread = self._thread
        self.flush(timeout)
        if thread is not None:
            thread.join(timeout)

    def _tally(self, run_id: str) -> TokenCount:
        with self._state:
            return self._tallies.setdefault(run_id, TokenCount())

    def _write_queued(self) -> None:
        while True:
            row = self._queue.get()
            if row is None:
                return
            self._write(row)
            with self._state:
                self._written += 1
                self._state.notify_all()

    def _write(self, row: ModelCall) -> None:
        while True:
            try:
                with self._sessions() as session:
                    session.add(row)
                    session.commit()
                return
            except OperationalError as exc:
                if not _is_locked(exc):
                    logger.error("model call %s was not recorded: %s", row.id, exc)
                    return
                logger.info("model call %s waits for the database lock", row.id)
                time.sleep(RETRY_S)
            except Exception:
                logger.exception("model call %s was not recorded", row.id)
                return


def _is_locked(error: OperationalError) -> bool:
    message = str(error.orig).lower()
    return "locked" in message or "busy" in message
