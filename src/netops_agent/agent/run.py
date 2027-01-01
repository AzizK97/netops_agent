import getpass

from langgraph.types import Command

from netops_agent.agent.graph import graph
from netops_agent.chatops import slack
from netops_agent.config import SLACK_ENABLED
from netops_agent.incident.runbook import new_incident_id
from netops_agent.incident.triage import fabric_alerts
from netops_agent.agent.tracing import setup


def _cfg(inc):
    return {"configurable": {"thread_id": inc}}


def pending(inc) -> list[dict]:
    snap = graph().get_state(_cfg(inc))
    return [i.value for t in snap.tasks for i in t.interrupts]


def outcome(inc) -> str:
    return graph().get_state(_cfg(inc)).values.get("outcome", "")


def show_box(p: dict) -> None:
    d = p["diagnosis"]
    print(f"\n┌─ APPROVAL NEEDED: {p['incident']}")
    print(f"│ cause: {d['cause']} on {d['node']} peer {d.get('peer')} (confidence {d['confidence']})")
    print(f"│ {d['summary']}")
    for e in p["evidence"]:
        print(f"│   {e['id']} {e['summary'][:120]}")
    print(f"│ action: {p['proposal']['action']} on {p['proposal']['node']}")
    for c in p["changes"]:
        print(f"│   {c}")
    print(f"└─ make approve INC={p['incident']}   |   make reject INC={p['incident']}\n")


def run(alerts=None, auto_approve=False) -> str:
    setup()
    alerts = alerts if alerts is not None else fabric_alerts()
    if not alerts:
        print("no fabric alerts firing")
        return ""
    inc = new_incident_id()
    graph().invoke({"incident_id": inc, "alerts": alerts, "evidence": [], "timeline": []}, _cfg(inc))
    if p := pending(inc):
        if auto_approve:
            resume(inc, "approve", by="eval")
        else:
            show_box(p[0])
            if SLACK_ENABLED:
                slack.post_approval(p[0])
    elif SLACK_ENABLED and not auto_approve and outcome(inc).startswith("escalated"):
        slack.post_escalation(inc, outcome(inc))     # B: the only message a human gets
    return inc


def resume(inc: str, decision: str, reason: str = "", by: str | None = None) -> None:
    setup()
    if not (p := pending(inc)):
        raise SystemExit(f"{inc} is not waiting for approval")
    who = by or getpass.getuser()
    graph().invoke(Command(resume={"decision": decision, "by": who, "reason": reason}), _cfg(inc))
    if SLACK_ENABLED:                  # no-op unless an approval box was posted for this incident
        slack.post_decision(p[0], decision, who, outcome(inc))
