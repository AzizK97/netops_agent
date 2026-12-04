import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from netops_agent.fabric.inventory import routers

NodeName = Literal[tuple(sorted(routers()))]  # Literal["leaf1", ..., "spine2"], from the inventory
Cause = Literal["config_drift", "transport_blocked", "link_down", "mtu", "unknown"]


class Evidence(BaseModel):
    id: str = ""
    tool: str
    args: dict = {}
    ok: bool = True
    summary: str
    data: Any = None
    ts: float = Field(default_factory=time.time)


class EvidenceLog:
    def __init__(self, start: int = 0):
        self.start, self.items = start, []

    def add(self, e: Evidence) -> Evidence:
        e.id = f"E{self.start + len(self.items) + 1}"
        self.items.append(e)
        return e


class Diagnosis(BaseModel):
    # Field ORDER matters: the LLM writes JSON in schema order. With `node` first it picked the
    # router where the alert fired before reasoning (bench 2026-12-04: 4/5 fixtures blamed the
    # spine). Reasoning first, conclusion last.
    summary: str = Field(description="one sentence for the on-call engineer: what is broken and where")
    evidence: list[str] = Field(description="evidence IDs that support the cause, e.g. ['E2','E5']")
    cause: Cause
    node: NodeName = Field(description="router where the cause is: the node of the cited evidence")
    peer: str | None = Field(None, description="interface on that router")
    confidence: float = Field(ge=0, le=1)


class Proposal(BaseModel):
    action: Literal["restore_intended", "escalate"]
    node: NodeName
    rationale: str


class PolicyResult(BaseModel):
    allowed: bool
    reasons: list[str] = []
