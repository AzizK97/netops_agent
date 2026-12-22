import getpass

from langgraph.types import Command

from netops_agent.agent.graph import graph
from netops_agent.incident.runbook import new_incident_id
from netops_agent.incident.triage import fabric_alerts
from netops_agent.agent.tracing import setup


def _cfg(inc):
    return {"configurable": {"thread_id": inc}}


def pending(inc) -> list[dict]:
    snap = graph().get_state(_cfg(inc))
    return [i.value for t in snap.tasks for i in t.interrupts]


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
    return inc


def resume(inc: str, decision: str, reason: str = "", by: str | None = None) -> None:
    setup()
    if not pending(inc):
        raise SystemExit(f"{inc} is not waiting for approval")
    graph().invoke(Command(resume={"decision": decision, "by": by or getpass.getuser(),
                                   "reason": reason}), _cfg(inc))
