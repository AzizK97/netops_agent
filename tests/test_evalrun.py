from netops_agent.experiments.evalrun import fresh_targets

CANDIDATES = [("leaf1", "eth1"), ("leaf1", "eth2"), ("leaf2", "eth1")]


def inj(node, peer, ts):
    return {"event": "fault_injected", "node": node, "peer": peer, "ts": ts}


def test_recently_broken_session_is_skipped():
    events = [inj("leaf1", "eth1", 1000)]
    assert fresh_targets(events, CANDIDATES, now=1300) == [("leaf1", "eth2"), ("leaf2", "eth1")]


def test_session_is_fresh_again_after_cooldown():
    events = [inj("leaf1", "eth1", 1000)]
    assert ("leaf1", "eth1") in fresh_targets(events, CANDIDATES, now=1000 + 601)


def test_other_events_do_not_count():
    events = [{"event": "fault_cleared", "node": "leaf1", "peer": "eth1", "ts": 1000}]
    assert fresh_targets(events, CANDIDATES, now=1001) == CANDIDATES
