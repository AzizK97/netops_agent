"""The only place that knows how to reach the LLM. Engine = URL, model = name (ADR-012)."""
import time
from functools import cache

from langchain_core.callbacks import BaseCallbackHandler
from langchain_openai import ChatOpenAI
from openai import Timeout

from netops_agent.config import LLM_API_KEY, LLM_MODEL, LLM_REASONING, LLM_URL
from netops_agent.events import log_event


class LLMTimer(BaseCallbackHandler):
    """One `llm_call` event per model call: graph node, duration, tokens."""

    def __init__(self):
        self._started: dict = {}          # run_id -> (start time, metadata)

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kw):
        self._started[run_id] = (time.time(), metadata or {})

    def on_llm_end(self, response, *, run_id, **kw):
        t0, meta = self._started.pop(run_id, (time.time(), {}))
        usage = getattr(response.generations[0][0].message, "usage_metadata", None) or {}
        log_event("llm_call", incident=meta.get("thread_id"), node=meta.get("langgraph_node"),
                  model=meta.get("ls_model_name"), seconds=round(time.time() - t0, 2),
                  prompt_tokens=usage.get("input_tokens"),
                  output_tokens=usage.get("output_tokens"))

    def on_llm_error(self, error, *, run_id, **kw):
        t0, meta = self._started.pop(run_id, (time.time(), {}))
        log_event("llm_error", incident=meta.get("thread_id"), node=meta.get("langgraph_node"),
                  seconds=round(time.time() - t0, 2), error=str(error)[:200])


# Generating can take minutes on a 4B model, but connecting should take milliseconds. A short
# connect timeout turns an unreachable endpoint (dead tunnel, IPv6 black hole) into a fast, clear
# error instead of a call that looks like a slow model.
TIMEOUT = Timeout(300, connect=10)


@cache
def chat(model: str = LLM_MODEL, url: str = LLM_URL, reasoning: str = LLM_REASONING) -> ChatOpenAI:
    extra = {"reasoning_effort": reasoning} if reasoning else {}
    return ChatOpenAI(base_url=url, model=model, api_key=LLM_API_KEY, temperature=0,
                      timeout=TIMEOUT, max_retries=1, callbacks=[LLMTimer()], **extra)
