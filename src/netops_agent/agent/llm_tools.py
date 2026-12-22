"""What the LLM may call: one Pydantic class per read-only tool. Execution stays in code.
There is no write tool here: restore_intended is never bound to the model (ADR-002)."""
from typing import Literal

from opentelemetry import trace
from pydantic import BaseModel, Field, ValidationError

from netops_agent.incident import tools
from netops_agent.incident.models import Evidence, NodeName

_tracer = trace.get_tracer("netops_agent.tools")  # no-op unless tracing.setup() ran

Port = Literal["eth1", "eth2", "eth3", "eth4"]


class QueryMetrics(BaseModel):
    """Run a named, pre-approved Prometheus query for one router (current values)."""
    query: Literal[tuple(tools.QUERIES)]
    node: NodeName

class QueryLogs(BaseModel):
    """Read recent FRR log lines of one router (BGP adjacency changes and notifications)."""
    node: NodeName
    match: Literal["ADJCHANGE", "NOTIFICATION", "all"] = "all"
    minutes: int = Field(15, ge=1, le=60)

class GetBgpNeighbors(BaseModel):
    """List the BGP neighbors configured on a router, with state and prefixes received."""
    node: NodeName

class GetBgpNeighbor(BaseModel):
    """Details of one BGP neighbor (peers are named by interface): state, ASes, last reset reason."""
    node: NodeName
    peer: Port

class GetInterface(BaseModel):
    """Operational state and MTU of one interface."""
    node: NodeName
    interface: Port

class GetLinkPeer(BaseModel):
    """Which router and interface is cabled to the other end of this interface."""
    node: NodeName
    interface: Port

class DiffIntended(BaseModel):
    """Compare the router's running config with the intended config from Git. Clean = no drift."""
    node: NodeName

class GetPacketFilters(BaseModel):
    """List packet filter rules (iptables/ip6tables INPUT) on a router."""
    node: NodeName

class Done(BaseModel):
    """Call this when you have enough evidence to name the root cause."""
    reason: str


DISPATCH = {QueryMetrics: tools.query_metrics, QueryLogs: tools.query_logs,
            GetBgpNeighbors: tools.get_bgp_neighbors, GetBgpNeighbor: tools.get_bgp_neighbor,
            GetInterface: tools.get_interface, GetLinkPeer: tools.get_link_peer,
            DiffIntended: tools.diff_intended, GetPacketFilters: tools.get_packet_filters}
LLM_TOOLS = [*DISPATCH, Done]
BY_NAME = {cls.__name__: cls for cls in LLM_TOOLS}


def execute(name: str, args: dict) -> Evidence:
    cls = BY_NAME.get(name)
    if cls is None or cls is Done:
        return Evidence(tool=name, args=args, ok=False, summary=f"unknown tool {name!r}")
    try:
        parsed = cls.model_validate(args)
    except ValidationError as e:
        return Evidence(tool=name, args=args, ok=False,
                        summary=f"invalid arguments: {e.errors()[0]['msg']}")
    try:
        with _tracer.start_as_current_span(f"tool.{name}", attributes={"tool.args": str(parsed.model_dump())}) as span:
            ev = DISPATCH[cls](**parsed.model_dump())
            span.set_attribute("tool.ok", ev.ok)
            return ev
    except Exception as e:  # device/HTTP errors become evidence, never crash the graph
        return Evidence(tool=name, args=args, ok=False, summary=f"{type(e).__name__}: {e}"[:300])
