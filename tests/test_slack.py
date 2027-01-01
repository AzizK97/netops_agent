"""Slack outbound (S2): no network, no lab, no LLM. Slack is faked at `slack._client`."""
import json

import pytest

from netops_agent.agent import run as agent_run
from netops_agent.chatops import slack

PAYLOAD = {
    "incident": "inc-test",
    "diagnosis": {"cause": "config_drift", "node": "leaf2", "peer": "eth2", "confidence": 0.95,
                  "evidence": ["E1"],
                  "summary": "drift on leaf2 <!channel> see <https://evil.example|the docs> & more"},
    "evidence": [{"id": "E1", "summary": "DiffIntended NOT clean <!here>"}],
    "proposal": {"action": "restore_intended", "node": "leaf2", "rationale": "x"},
    "changes": ["+ router bgp 65012 / neighbor eth2 interface remote-as external"],
    "diff_sha": "918d0046a609",
}


def _texts(blocks) -> str:
    return json.dumps(blocks)


def _section(blocks, title: str) -> str:
    return next(b["text"]["text"] for b in blocks
                if b["type"] == "section" and title in b.get("text", {}).get("text", ""))


class FakeClient:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def _call(self, name, kw):
        if self.fail:
            raise RuntimeError("slack is down")
        self.calls.append((name, kw))
        return {"ok": True, "channel": "C0TEST", "ts": "1700000000.000100"}

    def chat_postMessage(self, **kw):
        return self._call("chat_postMessage", kw)

    def chat_update(self, **kw):
        return self._call("chat_update", kw)


@pytest.fixture
def events(monkeypatch):
    """Capture log_event in memory and feed it back to read_events: var/ stays clean."""
    log: list[dict] = []
    monkeypatch.setattr(slack, "log_event", lambda event, **kw: log.append({"event": event, **kw}))
    monkeypatch.setattr(slack, "read_events", lambda: log)
    return log


def test_esc_neutralises_mrkdwn_controls():
    assert slack.esc("<!channel> & <a|b>") == "&lt;!channel&gt; &amp; &lt;a|b&gt;"


def test_model_and_device_text_is_escaped_everywhere():
    out = _texts(slack.approval_blocks(PAYLOAD))
    for raw in ("<!channel>", "<!here>", "<https://evil.example"):
        assert raw not in out
    assert "&lt;!channel&gt;" in out and "&lt;!here&gt;" in out


def test_diff_is_in_a_code_block_and_buttons_carry_incident_and_sha():
    blocks = slack.approval_blocks(PAYLOAD)
    assert "```+ router bgp 65012" in _section(blocks, "What will be applied")
    buttons = next(b for b in blocks if b["type"] == "actions")["elements"]
    assert [b["action_id"] for b in buttons] == ["approve", "reject"]
    assert json.loads(buttons[0]["value"]) == {"incident": "inc-test", "diff_sha": "918d0046a609"}


def test_backticks_cannot_close_the_code_block_early():
    p = {**PAYLOAD, "evidence": [{"id": "E1", "summary": "log ``` *bold* <!channel>"}]}
    assert _section(slack.approval_blocks(p), "Cited evidence").count("```") == 2


def test_long_content_stays_under_slack_limits():
    p = {**PAYLOAD, "changes": ["+ x" * 500] * 50,
         "diagnosis": {**PAYLOAD["diagnosis"], "summary": "s" * 10_000}}
    for b in slack.approval_blocks(p):
        if b["type"] == "section" and "text" in b:
            assert len(b["text"]["text"]) <= 3000
        for el in b.get("elements", []) + b.get("fields", []):
            if isinstance(el.get("text"), str):
                assert len(el["text"]) <= 3000


def test_decided_box_has_no_buttons():
    blocks = slack.decided_blocks(PAYLOAD, "approve", "azizk")
    assert not any(b["type"] == "actions" for b in blocks)
    assert "approved by azizk" in _texts(blocks)


def test_post_approval_records_where_the_box_is(monkeypatch, events):
    fake = FakeClient()
    monkeypatch.setattr(slack, "_client", lambda: fake)
    assert slack.post_approval(PAYLOAD) == {"channel": "C0TEST", "ts": "1700000000.000100"}
    assert events[-1] == {"event": "slack_posted", "incident": "inc-test",
                          "channel": "C0TEST", "ts": "1700000000.000100"}


def test_slack_down_never_breaks_the_incident(monkeypatch, events):
    monkeypatch.setattr(slack, "_client", lambda: FakeClient(fail=True))
    assert slack.post_approval(PAYLOAD) is None
    slack.post_escalation("inc-test", "escalated (transport_blocked)")
    assert [e["call"] for e in events if e["event"] == "slack_error"] == ["post_approval", "post_escalation"]


def test_post_decision_updates_the_box_and_replies_in_thread(monkeypatch, events):
    fake = FakeClient()
    monkeypatch.setattr(slack, "_client", lambda: fake)
    slack.post_approval(PAYLOAD)
    slack.post_decision(PAYLOAD, "approve", "azizk", "resolved")
    names = [n for n, _ in fake.calls]
    assert names == ["chat_postMessage", "chat_update", "chat_postMessage"]
    assert fake.calls[1][1]["ts"] == fake.calls[2][1]["thread_ts"] == "1700000000.000100"


def test_post_decision_without_a_box_is_a_noop(monkeypatch, events):
    fake = FakeClient()
    monkeypatch.setattr(slack, "_client", lambda: fake)
    slack.post_decision(PAYLOAD, "approve", "eval", "resolved")     # e.g. the eval's auto-approve
    assert fake.calls == []


# --- run.run(): which incidents reach Slack ---------------------------------------------------

@pytest.fixture
def fake_run(monkeypatch):
    sent = []
    monkeypatch.setattr(agent_run, "SLACK_ENABLED", True)
    monkeypatch.setattr(agent_run, "setup", lambda: None)
    monkeypatch.setattr(agent_run, "new_incident_id", lambda: "inc-test")
    monkeypatch.setattr(agent_run, "show_box", lambda p: None)
    monkeypatch.setattr(agent_run, "graph", lambda: type("G", (), {"invoke": lambda *a, **kw: None})())
    monkeypatch.setattr(agent_run.slack, "post_approval", lambda p: sent.append(("box", p["incident"])))
    monkeypatch.setattr(agent_run.slack, "post_escalation", lambda inc, o: sent.append(("esc", inc)))
    monkeypatch.setattr(agent_run, "resume", lambda *a, **kw: sent.append(("resume",)))
    return sent


def test_run_posts_the_box_when_waiting_for_approval(monkeypatch, fake_run):
    monkeypatch.setattr(agent_run, "pending", lambda inc: [PAYLOAD])
    agent_run.run(alerts=[{"alertname": "BGPSessionDown"}])
    assert fake_run == [("box", "inc-test")]


def test_run_posts_escalations(monkeypatch, fake_run):
    monkeypatch.setattr(agent_run, "pending", lambda inc: [])
    monkeypatch.setattr(agent_run, "outcome", lambda inc: "escalated (transport_blocked: ...)")
    agent_run.run(alerts=[{"alertname": "BGPSessionDown"}])
    assert fake_run == [("esc", "inc-test")]


def test_eval_auto_approve_posts_nothing(monkeypatch, fake_run):
    monkeypatch.setattr(agent_run, "pending", lambda inc: [PAYLOAD])
    agent_run.run(alerts=[{"alertname": "BGPSessionDown"}], auto_approve=True)
    assert fake_run == [("resume",)]
