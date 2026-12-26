"""OpenTelemetry tracing of the agent -> Phoenix. Turned on with TRACING=1 (config / .env).

LangChainInstrumentor turns every LangGraph node and LLM call into a span; the read-only tool
calls get manual spans in llm_tools.execute(). LangGraph's thread_id (= incident id) becomes the
session id, so the run and the later approve/reject process show up as one Phoenix session.
"""
from functools import cache

from netops_agent.config import TRACING, TRACING_URL


@cache  # once per process: eval calls run()+resume() many times; re-registering duplicates spans
def setup() -> None:
    if not TRACING:
        return
    from openinference.instrumentation.langchain import LangChainInstrumentor
    from phoenix.otel import register
    provider = register(project_name="netops_agent", endpoint=TRACING_URL, verbose=False)
    LangChainInstrumentor().instrument(tracer_provider=provider)
