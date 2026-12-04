"""Deterministic baseline for Scenario 01 (the 'script' mode). Same tools, policy, apply,
verify and report as the agent: only the diagnosis is a fixed decision tree."""
import getpass
import json
import time

from netops_agent.config import FIXTURES
from netops_agent.events import audit, log_event
from netops_agent.fabric.automation import render
from netops_agent.fabric.drift import diff_intended
from netops_agent.incident import report, tools
from netops_agent.incident.apply import restore_intended
from netops_agent.incident.models import Diagnosis, EvidenceLog, Proposal
from netops_agent.incident.policy import changes_in_flight, check
from netops_agent.incident.triage import fabric_alerts, triage
from netops_agent.incident.verify import verify


def new_incident_id() -> str:
    return time.strftime("inc-%Y%m%d-%H%M%S")


def _iface_on(scope, node):
    return next((i for link in scope["links"] for n, i in link if n == node), None)


def diagnose(scope: dict, ev: EvidenceLog) -> Diagnosis:
    for link in scope["links"]:
        for node, iface in link:
            e = ev.add(tools.get_interface(node, iface))
            if e.ok and e.data["operstate"] != "UP":
                return Diagnosis(node=node, peer=iface, cause="link_down", confidence=1.0,
                                 summary=f"{node} {iface} is {e.data['operstate']}", evidence=[e.id])
    for node in scope["nodes"]:
        e = ev.add(tools.diff_intended(node))
        if e.ok and not e.data["clean"]:
            return Diagnosis(node=node, peer=_iface_on(scope, node), cause="config_drift",
                             confidence=1.0, evidence=[e.id],
                             summary=f"{node} running config differs from Git: {e.data['changes']}")
    clean = [e.id for e in ev.items if e.tool == "diff_intended" and e.data["clean"]]
    for node in scope["nodes"]:
        f = ev.add(tools.get_packet_filters(node))
        logs = ev.add(tools.query_logs(node, "NOTIFICATION"))
        hold = [l for l in (logs.data or []) if "Hold Timer Expired" in l]
        if f.data["bgp_rules"] or hold:
            return Diagnosis(node=node, peer=_iface_on(scope, node), cause="transport_blocked",
                             confidence=0.9, evidence=[f.id, logs.id, *clean[:1]],
                             summary=f"config is clean, BGP transport blocked on {node}")
    return Diagnosis(node=scope["nodes"][0], cause="unknown", confidence=0.0, evidence=[],
                     summary="no rule matched")


def ask(diag, drift, auto: bool) -> dict:
    if auto:
        return {"decision": "approve", "by": "eval"}
    print(f"\n=== APPROVAL ===\n{diag.cause} on {diag.node}: {diag.summary}\n")
    print("\n".join(drift.changes))
    ans = input("\nApply restore_intended? [y/N] ").strip().lower()
    return {"decision": "approve" if ans == "y" else "reject", "by": getpass.getuser()}


def run(alerts: list[dict] | None = None, auto_approve: bool = False) -> dict:
    alerts = alerts if alerts is not None else fabric_alerts()
    if not alerts:
        print("no fabric alerts firing")
        return {}
    inc = new_incident_id()
    tl = lambda name, **kw: log_event(name, incident=inc, mode="script", **kw)  # noqa: E731
    st = {"incident_id": inc, "timeline": [tl("incident_opened")], "scope": triage(alerts)}
    ev = EvidenceLog()
    diag = diagnose(st["scope"], ev)
    st |= {"evidence": [e.model_dump() for e in ev.items], "diagnosis": diag.model_dump()}
    st["timeline"].append(tl("diagnosed", cause=diag.cause, node=diag.node))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / f"{inc}.json").write_text(json.dumps(
        {"scope": st["scope"], "evidence": st["evidence"], "expected": diag.model_dump()},
        indent=2, default=str))

    action = "restore_intended" if diag.cause == "config_drift" else "escalate"
    prop = Proposal(action=action, node=diag.node, rationale=f"rule: {diag.cause}")
    st["proposal"] = prop.model_dump()
    drift = None
    if action == "restore_intended":
        render(diag.node)
        drift = diff_intended(diag.node)
    pol = check(prop, diag, drift, changes_in_flight(inc))
    st["policy"] = {**pol.model_dump(), "changes": drift.changes if drift else []}
    audit("policy", incident=inc, **pol.model_dump())

    if action == "escalate" or not pol.allowed:
        st["outcome"] = "escalated"
        st["timeline"].append(tl("escalated", reason=diag.cause if pol.allowed else pol.reasons))
        audit("escalated", incident=inc)
    else:
        st["approval"] = ask(diag, drift, auto_approve)
        audit("approval", incident=inc, diff_sha=drift.sha, **st["approval"])
        if st["approval"]["decision"] != "approve":
            st["outcome"] = "rejected"
        else:
            st["applied"] = restore_intended(diag.node, drift.sha, inc)
            st["verification"] = verify(st["scope"]["nodes"])
            st["outcome"] = "resolved" if st["verification"]["passed"] else "verify_failed"
            audit("verified" if st["verification"]["passed"] else "verify_failed", incident=inc)
            # verify() already logged verified/verify_failed to events.jsonl: only copy it into the report
            st["timeline"].append({"ts": time.time(), "event": "verified" if st["verification"]["passed"] else "verify_failed"})
    print(f"[{inc}] {st['outcome']}: report {report.write(st)}")
    return st
