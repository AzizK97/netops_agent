import json

from netops_agent import events
from netops_agent.experiments import faults


def _log(tmp_path, records):
    p = tmp_path / "events.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in records))
    return p


def test_overlapping_faults_stay_open_until_each_is_cleared(tmp_path, monkeypatch):
    p = _log(tmp_path, [
        {"ts": 1, "event": "fault_injected", "variant": "A2", "node": "leaf2", "peer": "eth1"},
        {"ts": 2, "event": "fault_injected", "variant": "B",  "node": "leaf3", "peer": "eth1"},
        {"ts": 3, "event": "fault_cleared",  "variant": "B",  "node": "leaf3", "peer": "eth1"},
    ])
    monkeypatch.setattr(faults, "read_events", lambda: events.read_events(p))

    still = faults.open_faults()

    assert [(f["variant"], f["node"]) for f in still] == [("A2", "leaf2")]


class _Drift:
    def __init__(self, clean):
        self.clean = clean


def _no_device(monkeypatch, clean):
    calls = []
    monkeypatch.setattr(faults, "_check", lambda *a: None)
    monkeypatch.setattr(faults, "diff_intended", lambda node: _Drift(clean))
    monkeypatch.setattr(faults, "converge", lambda node: calls.append(("converge", node)) or (True, 1, ""))
    monkeypatch.setattr(faults, "log_event", lambda name, **kw: {"event": name, **kw})
    return calls


def test_clear_after_the_agent_fixed_it_only_closes_the_log(monkeypatch):
    calls = _no_device(monkeypatch, clean=True)
    e = faults.clear("A1", "leaf2", "eth2")
    assert e["event"] == "fault_cleared" and e["already_fixed"] is True
    assert calls == []                                    # no pointless frr-reload


def test_clear_still_converges_a_real_drift(monkeypatch):
    calls = _no_device(monkeypatch, clean=False)
    e = faults.clear("A1", "leaf2", "eth2")
    assert calls == [("converge", "leaf2")] and "already_fixed" not in e


def test_b_is_present_only_while_the_drop_rules_are_there(monkeypatch):
    rules = ("-P INPUT ACCEPT\n"
             "-A INPUT -i eth1 -p tcp -m tcp --dport 179 -j DROP\n"
             "-A INPUT -i eth1 -p tcp -m tcp --sport 179 -j DROP\n")
    monkeypatch.setattr(faults, "run", lambda node, argv, **kw: rules)
    assert faults.still_present("B", "leaf3", "eth1")
    assert not faults.still_present("B", "leaf3", "eth2")  # other port: not this fault
    monkeypatch.setattr(faults, "run", lambda node, argv, **kw: "-P INPUT ACCEPT\n")
    assert not faults.still_present("B", "leaf3", "eth1")
