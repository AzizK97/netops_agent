import operator
from typing import Annotated, TypedDict


class IncidentState(TypedDict, total=False):
    """JSON-friendly on purpose: checkpoints cleanly to SQLite. Pydantic only at the edges."""
    incident_id: str
    alerts: list[dict]
    scope: dict                                   # from triage()
    evidence: Annotated[list[dict], operator.add] # E1, E2, ... appended by nodes
    feedback: list[str]                           # why the last diagnosis was rejected
    loops: int
    diagnosis: dict | None
    proposal: dict | None
    policy: dict | None                           # + changes, diff_sha (rendered by code)
    approval: dict | None
    applied: dict | None
    verification: dict | None
    outcome: str
    timeline: Annotated[list[dict], operator.add]
