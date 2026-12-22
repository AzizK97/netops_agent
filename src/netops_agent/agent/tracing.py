import os

def setup() -> None:
    if os.getenv("TRACING") != "1":
        return
    from phoenix.otel import register
    from openinference.instrumentation.langchain import LangChainInstrumentor
    provider = register(project_name="netops_agent",
                        endpoint=os.getenv("OTL_ENDPOINT", "http://localhost:6006/v1/traces"))
    LangChainInstrumentor().instrument(tracer_provider=provider)

