import sqlite3
from functools import cache

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from netops_agent.agent import nodes as n
from netops_agent.agent.state import IncidentState
from netops_agent.config import CHECKPOINTS


def after_diagnose(s):
    if s.get("diagnosis"):
        return "propose_fix"
    return "escalate" if s["loops"] >= n.MAX_LOOPS else "gather_evidence"


def after_policy(s):
    if s["proposal"]["action"] == "escalate" or not s["policy"]["allowed"]:
        return "escalate"
    return "human_approval"


def after_approval(s):
    return "apply" if s["approval"]["decision"] == "approve" else "escalate"


def after_apply(s):
    return "verify" if s["applied"]["ok"] else "escalate"


def after_verify(s):
    return "report" if s["verification"]["passed"] else "escalate"


def build() -> StateGraph:
    b = StateGraph(IncidentState)
    for name in ("triage", "gather_evidence", "diagnose", "propose_fix", "policy_check",
                 "human_approval", "apply", "verify", "escalate", "report"):
        b.add_node(name, getattr(n, name))
    b.add_edge(START, "triage")
    b.add_edge("triage", "gather_evidence")
    b.add_edge("gather_evidence", "diagnose")
    b.add_conditional_edges("diagnose", after_diagnose, ["propose_fix", "gather_evidence", "escalate"])
    b.add_edge("propose_fix", "policy_check")
    b.add_conditional_edges("policy_check", after_policy, ["human_approval", "escalate"])
    b.add_conditional_edges("human_approval", after_approval, ["apply", "escalate"])
    b.add_conditional_edges("apply", after_apply, ["verify", "escalate"])
    b.add_conditional_edges("verify", after_verify, ["report", "escalate"])
    b.add_edge("escalate", "report")
    b.add_edge("report", END)
    return b


@cache
def graph():
    CHECKPOINTS.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CHECKPOINTS, check_same_thread=False)
    return build().compile(checkpointer=SqliteSaver(conn))
