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
    node: NodeName
    peer: str | None = None
    cause: Cause
    summary: str = Field(description="one sentence for the on-call engineer")
    evidence: list[str] = Field(description="evidence IDs that support the cause, e.g. ['E2','E5']")
    confidence: float = Field(ge=0, le=1)


class Proposal(BaseModel):
    action: Literal["restore_intended", "escalate"]
    node: NodeName
    rationale: str


class PolicyResult(BaseModel):
    allowed: bool
    reasons: list[str] = []
