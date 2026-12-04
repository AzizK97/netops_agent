from netops_agent.incident.triage import triage


def test_spine_alert_pulls_in_the_leaf():
    a = {"fingerprint": "x", "labels": {"alertname": "BGPSessionDown", "node": "spine1",
                                        "peer": "eth2", "severity": "critical"}}
    s = triage([a, a])                       # duplicate is dropped
    assert s["nodes"] == ["leaf2", "spine1"]
    assert s["links"] == [[["leaf2", "eth1"], ["spine1", "eth2"]]]
    assert len(s["alerts"]) == 1


def test_both_ends_alerting_is_one_link():
    a = {"fingerprint": "a", "labels": {"alertname": "BGPSessionDown", "node": "spine1", "peer": "eth2"}}
    b = {"fingerprint": "b", "labels": {"alertname": "BGPSessionDown", "node": "leaf2", "peer": "eth1"}}
    s = triage([a, b])
    assert s["nodes"] == ["leaf2", "spine1"] and len(s["links"]) == 1
