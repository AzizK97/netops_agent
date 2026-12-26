"""Graph-node regressions from inc-20261222-181138 (A1 leaf2 eth2): no LLM, no lab."""
from langchain_core.messages import AIMessage

from netops_agent.agent import nodes as n
from netops_agent.incident.models import Evidence

STATE = {"incident_id": "inc-test", "scope": {"alerts": [], "nodes": ["leaf2", "spine2"], "links": []}}


def _quiet(monkeypatch):
    monkeypatch.setattr(n, "log_event", lambda *a, **kw: {})   # keep var/events.jsonl clean
    monkeypatch.setattr(n, "_say", lambda *a: None)


def test_diagnose_passes_feedback_on(monkeypatch):
    _quiet(monkeypatch)
    seen = {}

    def fake(scope, evidence, feedback, **kw):
        seen["feedback"] = feedback
        return {"cause": "config_drift", "node": "leaf2", "peer": "eth2", "confidence": 0.95,
                "evidence": ["E8"]}, []

    monkeypatch.setattr(n, "diagnose_from", fake)
    n.diagnose({**STATE, "evidence": [], "loops": 1,
                "feedback": ["config_drift on leaf2 needs a cited non-clean diff_intended for leaf2"]})
    assert seen["feedback"] == ["config_drift on leaf2 needs a cited non-clean diff_intended for leaf2"]


def test_diagnose_prompt_is_a_checklist_not_a_verdict():
    from netops_agent.agent.prompts import diagnose_brief
    text = diagnose_brief(STATE["scope"], [], ["config_drift on leaf2 needs a cited non-clean diff_intended"])
    assert "check your citations" in text and "needs a cited non-clean diff_intended" in text
    assert "rejected" not in text and "Gather" not in text
    assert "check your citations" not in diagnose_brief(STATE["scope"], [], [])


class _DoneLLM:
    def bind_tools(self, tools):
        return self

    def invoke(self, msgs):
        return AIMessage(content="", tool_calls=[{"name": "Done", "args": {}, "id": "c1"}])


def _fake_execute(name, args):
    return Evidence(tool="diff_intended", args=args, ok=True, summary=f"{args['node']}: clean",
                    data={"clean": True, "changes": []})


def test_first_pass_seeds_diff_for_every_node(monkeypatch):
    _quiet(monkeypatch)
    calls = []
    monkeypatch.setattr(n, "chat", lambda *a, **kw: _DoneLLM())
    monkeypatch.setattr(n, "execute", lambda name, args: calls.append((name, args)) or _fake_execute(name, args))
    out = n.gather_evidence({**STATE, "evidence": [], "feedback": []})
    assert calls == [("DiffIntended", {"node": "leaf2"}), ("DiffIntended", {"node": "spine2"})]
    assert [e["id"] for e in out["evidence"]] == ["E1", "E2"]


def test_second_pass_does_not_seed_again(monkeypatch):
    _quiet(monkeypatch)
    calls = []
    monkeypatch.setattr(n, "chat", lambda *a, **kw: _DoneLLM())
    monkeypatch.setattr(n, "execute", lambda name, args: calls.append(name) or _fake_execute(name, args))
    have = [_fake_execute("DiffIntended", {"node": "leaf2"}).model_dump() | {"id": "E1"}]
    out = n.gather_evidence({**STATE, "evidence": have, "feedback": ["x"]})
    assert calls == [] and out["evidence"] == []
