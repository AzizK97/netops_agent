import time

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.types import interrupt

from netops_agent.agent.llm import chat
from netops_agent.agent.llm_tools import LLM_TOOLS, execute
from netops_agent.agent.prompts import (SYSTEM_DIAGNOSE, SYSTEM_EVIDENCE, SYSTEM_PROPOSE, brief,
                                        diagnose_brief, render_evidence)
from netops_agent.config import LLM_MODEL, LLM_URL
from netops_agent.events import audit, log_event
from netops_agent.fabric.automation import render
from netops_agent.fabric.drift import diff_intended
from netops_agent.incident import report as report_mod
from netops_agent.incident.apply import restore_intended
from netops_agent.incident.models import Diagnosis, Proposal
from netops_agent.incident.policy import changes_in_flight, check
from netops_agent.incident.triage import triage as triage_fn
from netops_agent.incident.verify import verify as verify_fn

MAX_TOOL_CALLS, MAX_LOOPS, MIN_CONFIDENCE = 8, 3, 0.7


def _ev(state, name, **kw):
    return log_event(name, incident=state["incident_id"], mode="agent", **kw)


def _say(state, msg):
    print(f"[{state['incident_id']}] {msg}", flush=True)


def triage(state):
    scope = triage_fn(state["alerts"])
    _say(state, f"triage: {len(scope['alerts'])} alerts, nodes {scope['nodes']}, links {scope['links']}")
    return {"scope": scope, "loops": 0, "feedback": [],
            "timeline": [_ev(state, "incident_opened", nodes=scope["nodes"])]}


def _seed(state) -> list[dict]:
    """First pass only: code runs DiffIntended on every router in scope, so config drift is never
    missed because the model skipped it (inc-20261222-181138). Read-only, outside the LLM budget."""
    seeded = []
    for node in state["scope"]["nodes"]:
        e = execute("DiffIntended", {"node": node}).model_dump()
        e["id"] = f"E{len(seeded) + 1}"
        seeded.append(e)
        _say(state, f"  {e['id']} DiffIntended({{'node': '{node}'}}) [seeded] -> {e['summary'][:100]}")
    return seeded


def gather_evidence(state):
    llm = chat().bind_tools(LLM_TOOLS)
    seeded = [] if state.get("evidence") else _seed(state)
    have = [*state.get("evidence", []), *seeded]
    msgs = [SystemMessage(SYSTEM_EVIDENCE),
            HumanMessage(brief(state["scope"], have, state.get("feedback", [])))]
    new: list[dict] = []
    while len(new) < MAX_TOOL_CALLS:
        ai = llm.invoke(msgs)
        msgs.append(ai)
        if not ai.tool_calls:
            _say(state, f"evidence: model stopped without a tool call ({(ai.content or '')[:80]!r})")
            break
        done = False
        for call in ai.tool_calls:
            if call["name"] == "Done":
                done = True
                msgs.append(ToolMessage("ok", tool_call_id=call["id"]))
                continue
            if len(new) >= MAX_TOOL_CALLS:
                msgs.append(ToolMessage("tool budget exhausted", tool_call_id=call["id"]))
                continue
            e = execute(call["name"], call["args"]).model_dump()
            e["id"] = f"E{len(have) + len(new) + 1}"
            new.append(e)
            _say(state, f"  {e['id']} {call['name']}({call['args']}) -> {e['summary'][:110]}")
            msgs.append(ToolMessage(render_evidence(e), tool_call_id=call["id"]))
        if done:
            _say(state, "evidence: model called Done")
            break
    return {"evidence": [*seeded, *new],
            "timeline": [_ev(state, "evidence_gathered", calls=len(new), seeded=len(seeded))]}


def validate_diagnosis(d: Diagnosis, evidence: list[dict]) -> list[str]:
    by_id = {e["id"]: e for e in evidence}
    problems = [f"{i} does not exist" for i in d.evidence if i not in by_id]
    cited = [by_id[i] for i in d.evidence if i in by_id and by_id[i]["ok"]]

    def cited_tool(tool, node, pred):
        return any(e["tool"] == tool and e["args"].get("node") == node and pred(e["data"]) for e in cited)

    if d.cause == "config_drift" and not cited_tool("diff_intended", d.node, lambda x: not x["clean"]):
        problems.append(f"config_drift on {d.node} needs a cited non-clean diff_intended for {d.node}")
    if d.cause == "link_down" and not cited_tool("get_interface", d.node, lambda x: x["operstate"] != "UP"):
        problems.append(f"link_down on {d.node} needs a cited get_interface on {d.node} that is not UP")
    if d.cause == "transport_blocked" and not any(e["tool"] == "diff_intended" and e["data"]["clean"] for e in cited):
        problems.append("transport_blocked needs a cited clean diff_intended (config ruled out)")
    dirty = [e["args"].get("node") for e in cited if e["tool"] == "diff_intended" and not e["data"]["clean"]]
    if d.cause == "unknown" and dirty:
        problems.append(f"cause unknown, but the cited diff_intended on {', '.join(dirty)} is NOT clean "
                        "(config drift): re-read it")
    if d.cause != "unknown" and d.confidence < MIN_CONFIDENCE:
        problems.append(f"confidence {d.confidence} is below {MIN_CONFIDENCE}")
    return problems


def diagnose_from(scope, evidence, feedback, model=None, url=None):
    """Shared by the graph node and the offline benchmark."""
    llm = chat(model or LLM_MODEL, url or LLM_URL).with_structured_output(
        Diagnosis, method="json_schema")
    d = llm.invoke([SystemMessage(SYSTEM_DIAGNOSE), HumanMessage(diagnose_brief(scope, evidence, feedback))])
    return d.model_dump(), validate_diagnosis(d, evidence)


def diagnose(state):
    # the last check's problems go in as a neutral citation checklist (diagnose_brief), never as
    # "your diagnosis was rejected... gather evidence": that wording flipped a right config_drift
    # into unknown (inc-20261222-181138)
    d, problems = diagnose_from(state["scope"], state.get("evidence", []), state.get("feedback", []))
    loops = state.get("loops", 0) + 1
    if problems:
        _say(state, f"diagnosis REJECTED by code checks ({d['cause']}@{d['node']}): {problems}")
        return {"diagnosis": None, "feedback": problems, "loops": loops,
                "timeline": [_ev(state, "diagnosis_rejected", problems=problems)]}
    _say(state, f"diagnosis: {d['cause']} on {d['node']} {d.get('peer')} "
                f"conf={d['confidence']} cites {d['evidence']}")
    return {"diagnosis": d, "feedback": [], "loops": loops,
            "timeline": [_ev(state, "diagnosed", cause=d["cause"], node=d["node"])]}


def propose_fix(state):
    d = state["diagnosis"]
    if d["cause"] == "unknown":
        p = Proposal(action="escalate", node=d["node"], rationale="root cause unknown")
    else:
        p = chat().with_structured_output(Proposal, method="json_schema").invoke(
            [SystemMessage(SYSTEM_PROPOSE), HumanMessage(str(d))])
    _say(state, f"proposal: {p.action} on {p.node} ({p.rationale[:80]})")
    return {"proposal": p.model_dump(),
            "timeline": [_ev(state, "proposed", action=p.action, node=p.node)]}


def policy_check(state):
    p, d = Proposal(**state["proposal"]), Diagnosis(**state["diagnosis"])
    drift = None
    if p.action == "restore_intended":
        render(p.node)                       # the diff is rendered by code, from Git
        drift = diff_intended(p.node)
    res = check(p, d, drift, changes_in_flight(state["incident_id"]))
    audit("policy", incident=state["incident_id"], **res.model_dump())
    _say(state, "policy: " + ("allowed" if res.allowed else f"DENIED {res.reasons}"))
    return {"policy": {**res.model_dump(), "changes": drift.changes if drift else [],
                       "diff_sha": drift.sha if drift else None},
            "timeline": [_ev(state, "policy", allowed=res.allowed, reasons=res.reasons)]}


def human_approval(state):
    # interrupt() re-runs this node on resume: nothing with side effects before it
    decision = interrupt({"incident": state["incident_id"], "diagnosis": state["diagnosis"],
                          "evidence": [e for e in state["evidence"]
                                       if e["id"] in state["diagnosis"]["evidence"]],
                          "proposal": state["proposal"], "changes": state["policy"]["changes"],
                          "diff_sha": state["policy"]["diff_sha"]})
    audit("approval", incident=state["incident_id"], diff_sha=state["policy"]["diff_sha"], **decision)
    _say(state, f"approval: {decision['decision']} by {decision['by']}")
    return {"approval": {**decision, "ts": time.time()},
            "timeline": [_ev(state, "approval", **decision)]}


def apply(state):
    r = restore_intended(state["proposal"]["node"], state["policy"]["diff_sha"], state["incident_id"])
    _say(state, f"apply: ok={r['ok']} passes={r.get('passes')} {r.get('reason', '')}")
    return {"applied": r, "timeline": [_ev(state, "applied", ok=r["ok"])]}


def verify(state):
    v = verify_fn(state["scope"]["nodes"])
    audit("verified" if v["passed"] else "verify_failed", incident=state["incident_id"])
    _say(state, f"verify: passed={v['passed']} after {v['elapsed']} s")
    return {"verification": v, "outcome": "resolved" if v["passed"] else "verify_failed",
            "timeline": [{"ts": time.time(), "event": "verified" if v["passed"] else "verify_failed"}]}


def escalate(state):
    if state.get("approval") and state["approval"]["decision"] != "approve":
        why = f"rejected by {state['approval']['by']}"
    elif state.get("applied") and not state["applied"]["ok"]:
        why = f"apply failed: {state['applied'].get('reason')}"
    elif state.get("verification") and not state["verification"]["passed"]:
        why = "verification failed after apply"
    elif state.get("policy") and not state["policy"]["allowed"]:
        why = "policy denied: " + "; ".join(state["policy"]["reasons"])
    elif state.get("diagnosis") is None:
        why = f"no valid diagnosis after {state.get('loops')} loops: {state.get('feedback')}"
    else:
        why = f"{state['diagnosis']['cause']}: not fixable by restore_intended"
    audit("escalated", incident=state["incident_id"], reason=why)
    _say(state, f"ESCALATED: {why}")
    return {"outcome": f"escalated ({why})", "timeline": [_ev(state, "escalated", reason=why)]}


def report(state):
    path = report_mod.write(state)
    _say(state, f"{state.get('outcome')}: report {path}")
    return {}
