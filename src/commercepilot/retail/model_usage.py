from threading import Lock

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult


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
        with self._lock:
            if usage is None:
                self._counts["unreported_calls"] += 1
                return
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                self._counts[key] += usage[key]
            self._counts["reported_calls"] += 1

    def on_llm_error(self, error: BaseException, **kwargs) -> None:
        with self._lock:
            self._counts["unreported_calls"] += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return self._counts.copy()
