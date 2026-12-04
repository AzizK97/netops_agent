"""Deterministic guardrails between a proposal and the approval screen (ADR-002, ADR-007)."""
from netops_agent.config import AUDIT
from netops_agent.events import read_events
from netops_agent.fabric.drift import Drift
from netops_agent.fabric.inventory import routers
from netops_agent.incident.models import Diagnosis, PolicyResult, Proposal

ACTIONS = {"restore_intended", "escalate"}
MAX_LINES = 5
STANZAS = ("router bgp", "interface ")


def changes_in_flight(exclude: str | None = None) -> list[str]:
    """Incidents whose last audited step is 'applied' (a change not verified yet)."""
    state = {}
    for e in read_events(AUDIT):
        inc = e.get("incident")
        if inc and inc != exclude and e["event"] in ("applied", "verified", "verify_failed", "escalated"):
            state[inc] = e["event"]
    return [inc for inc, last in state.items() if last == "applied"]


def check(p: Proposal, d: Diagnosis, drift: Drift | None, in_flight: list[str] = ()) -> PolicyResult:
    r: list[str] = []
    if p.action not in ACTIONS:
        r.append(f"action {p.action!r} is not allow-listed")
    if p.node not in routers():
        r.append(f"unknown node {p.node!r}")
    if p.action == "escalate" or r:
        return PolicyResult(allowed=not r, reasons=r)

    if p.node != d.node:
        r.append(f"proposal targets {p.node} but the diagnosis is about {d.node}")
    if d.cause != "config_drift":
        r.append(f"restore_intended only fixes config_drift, diagnosis says {d.cause}")
    if drift is None or drift.node != p.node:
        r.append("no diff rendered for the target node")
    elif drift.clean:
        r.append("diff is empty: restoring would change nothing")
    else:
        if len(drift.changes) > MAX_LINES:
            r.append(f"diff changes {len(drift.changes)} lines (max {MAX_LINES})")
        outside = [c for c in drift.changes if not c[2:].startswith(STANZAS)]
        if outside:
            r.append(f"diff touches lines outside router bgp / interface: {outside}")
    if in_flight:
        r.append(f"change in flight from {', '.join(in_flight)}: one change at a time")
    return PolicyResult(allowed=not r, reasons=r)
