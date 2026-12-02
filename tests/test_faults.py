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
