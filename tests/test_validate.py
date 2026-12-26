"""Code-side checks that stop a wrong LLM diagnosis before it reaches the approval box."""
from netops_agent.agent.nodes import validate_diagnosis
from netops_agent.incident.models import Diagnosis

EV = [
    {"id": "E1", "tool": "diff_intended", "args": {"node": "leaf2"}, "ok": True,
     "summary": "", "data": {"clean": False, "changes": ["+ x"]}},
    {"id": "E2", "tool": "diff_intended", "args": {"node": "spine1"}, "ok": True,
     "summary": "", "data": {"clean": True, "changes": []}},
    {"id": "E3", "tool": "get_interface", "args": {"node": "leaf2", "interface": "eth1"}, "ok": True,
     "summary": "", "data": {"operstate": "UP"}},
]


def d(**kw):
    base = dict(node="leaf2", peer="eth1", cause="config_drift", summary="x",
                evidence=["E1"], confidence=0.9)
    return Diagnosis(**{**base, **kw})


def test_good_drift_diagnosis():
    assert validate_diagnosis(d(), EV) == []

def test_invented_evidence_id():
    assert any("E9 does not exist" in p for p in validate_diagnosis(d(evidence=["E1", "E9"]), EV))

def test_drift_on_wrong_node():               # alert on the spine, blame the spine: rejected
    assert validate_diagnosis(d(node="spine1", evidence=["E2"]), EV)

def test_transport_needs_clean_diff():
    assert validate_diagnosis(d(cause="transport_blocked", evidence=["E3"]), EV)
    assert validate_diagnosis(d(cause="transport_blocked", evidence=["E2"]), EV) == []

def test_link_down_needs_interface_not_up():
    assert validate_diagnosis(d(cause="link_down", evidence=["E3"]), EV)

def test_low_confidence():
    assert validate_diagnosis(d(confidence=0.5), EV)

def test_unknown_while_citing_a_dirty_diff():   # inc-20261222-181138: E8 not clean, model said unknown
    assert validate_diagnosis(d(cause="unknown", node="spine2", evidence=["E1"], confidence=0.6), EV)
    assert validate_diagnosis(d(cause="unknown", node="spine1", evidence=["E2"], confidence=0.6), EV) == []
