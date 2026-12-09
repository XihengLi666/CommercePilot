from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

_turn_usage: ContextVar[ModelUsage | None] = ContextVar("turn_usage", default=None)


@contextmanager
def track_turn_usage(usage: ModelUsage):
    token = _turn_usage.set(usage)
    try:
        yield
    finally:
        _turn_usage.reset(token)


class ModelUsage(BaseCallbackHandler):
    """Accumulate provider-reported usage for the current service process."""

    run_inline = True

    def __init__(self):
        self._lock = Lock()
        self._counts = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "reported_calls": 0,
            "unreported_calls": 0,
        }

    def on_llm_end(self, response: LLMResult, **kwargs) -> None:
        # The provider can attach the same request-wide usage to each sampled choice.
        # Record one set of usage for this model call.
        usage = next(
            (
                generation.message.usage_metadata
                for group in response.generations
                for generation in group
                if isinstance(generation, ChatGeneration)
                and isinstance(generation.message, AIMessage)
                and generation.message.usage_metadata
            ),
            None,
        )
        self._record_call(usage)

    def _record_call(self, usage) -> None:
        self._add_call(usage)
        if (turn := _turn_usage.get()) is not None and turn is not self:
            turn._add_call(usage)

    def _add_call(self, usage) -> None:
        with self._lock:
            if usage is None:
                self._counts["unreported_calls"] += 1
                return
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                self._counts[key] += usage[key]
            self._counts["reported_calls"] += 1

    def on_llm_error(self, error: BaseException, **kwargs) -> None:
        self._record_call(None)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return self._counts.copy()
