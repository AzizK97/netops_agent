from netops_agent.fabric.drift import Drift
from netops_agent.incident.models import Diagnosis, Proposal
from netops_agent.incident.policy import check

NEIGHBOR = "router bgp 65012 / neighbor eth1 interface remote-as external"


def diag(node="leaf2", cause="config_drift"):
    return Diagnosis(node=node, peer="eth1", cause=cause, summary="x", evidence=["E1"], confidence=0.9)


def prop(node="leaf2", action="restore_intended"):
    return Proposal(action=action, node=node, rationale="x")


def drift(node="leaf2", add=(NEIGHBOR,)):
    return Drift(node, list(add), [])


def test_happy_path():
    assert check(prop(), diag(), drift()).allowed

def test_escalate_always_allowed():
    assert check(prop(action="escalate"), diag(cause="transport_blocked"), None).allowed

def test_empty_diff_denied():            # variant B: config is clean, nothing to restore
    assert not check(prop(), diag(), drift(add=())).allowed

def test_wrong_node_denied():
    assert not check(prop(node="spine1"), diag(), drift("spine1")).allowed

def test_cause_must_be_drift():
    assert not check(prop(), diag(cause="transport_blocked"), drift()).allowed

def test_blast_radius():
    assert not check(prop(), diag(), drift(add=[NEIGHBOR] * 6)).allowed

def test_outside_stanza():
    assert not check(prop(), diag(), drift(add=["ip route 0.0.0.0/0 192.0.2.1"])).allowed

def test_not_allow_listed_action():      # bypasses Pydantic, as a buggy caller could
    p = Proposal.model_construct(action="run_command", node="leaf2", rationale="x")
    assert not check(p, diag(), drift()).allowed

def test_unknown_node():
    p = Proposal.model_construct(action="restore_intended", node="core9", rationale="x")
    assert not check(p, diag(), drift()).allowed

def test_one_change_at_a_time():
    assert not check(prop(), diag(), drift(), in_flight=["inc-1"]).allowed
