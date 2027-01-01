"""Slack ChatOps, outbound half (ADR-014, Slack ChatOps Roadmap S2).

Posts the approval box when the graph stops at `human_approval`, posts escalations, and after a
decision marks the box as decided and posts the outcome in its thread. Buttons do nothing yet:
the inbound half (Socket Mode, S3) will call the same `agent.run.resume()` as `make approve`.

Safety:
- Every string that came from the model or a device is escaped (`esc`) or put in a code block.
  In Slack mrkdwn, `<!channel>` pings everyone and `<https://x|text>` hides a link, and device
  logs are attacker-writable (see the hand-b-injection fixture).
- Slack is a second way to approve, never a dependency: every function here swallows its own
  errors (logged as `slack_error`), so the incident stays approvable with `make approve`.
"""
import json

from slack_sdk import WebClient

from netops_agent.config import SLACK_BOT_TOKEN, SLACK_CHANNEL
from netops_agent.events import log_event, read_events

TEXT_MAX = 2900          # a section's text is capped at 3000 characters by Slack
HEADER_MAX = 150         # plain_text header limit


def esc(s) -> str:
    """Slack mrkdwn has exactly three control characters."""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _code(text: str) -> str:
    # a ``` inside the content would close the code block early and let the rest render as mrkdwn
    body = esc(text).replace("```", "'''")
    return f"```{body[:TEXT_MAX - 7]}```"


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:TEXT_MAX]}}


def _summary_blocks(p: dict) -> list[dict]:
    """Everything in the box except the buttons: shared by the open and the decided box."""
    d, pr = p["diagnosis"], p["proposal"]
    evidence = "\n".join(f"{e['id']} {e['summary'][:160]}" for e in p.get("evidence", [])) or "(none)"
    changes = "\n".join(p.get("changes", [])) or "(no changes)"
    return [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": f"Approval needed: {p['incident']}"[:HEADER_MAX]}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Cause*\n{esc(d['cause'])} on `{esc(d['node'])}` "
                                       f"peer `{esc(d.get('peer') or '-')}`"},
            {"type": "mrkdwn", "text": f"*Action*\n{esc(pr['action'])} on `{esc(pr['node'])}`"}]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": (
            f"model summary (unverified, confidence {d['confidence']}): {esc(d['summary'])}")[:TEXT_MAX]}]},
        _section(f"*Cited evidence*\n{_code(evidence)}"),
        _section(f"*What will be applied* (rendered from Git, diff {esc(p.get('diff_sha'))})\n"
                 f"{_code(changes)}"),
    ]


def approval_blocks(p: dict) -> list[dict]:
    """The `interrupt()` payload as Block Kit. Pure data, no network: unit-tested."""
    value = json.dumps({"incident": p["incident"], "diff_sha": p.get("diff_sha")})
    return [*_summary_blocks(p),
            {"type": "actions", "block_id": "decision", "elements": [
                {"type": "button", "action_id": "approve", "style": "primary", "value": value,
                 "text": {"type": "plain_text", "text": "Approve"}},
                {"type": "button", "action_id": "reject", "style": "danger", "value": value,
                 "text": {"type": "plain_text", "text": "Reject"}}]},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": (
                f"or from the terminal: `make approve INC={esc(p['incident'])}` / "
                f"`make reject INC={esc(p['incident'])}`")}]}]


def decided_blocks(p: dict, decision: str, by: str) -> list[dict]:
    """Same box, buttons replaced by who decided: an old box can't be clicked by mistake."""
    mark = ":white_check_mark: approved" if decision == "approve" else ":x: rejected"
    return [*_summary_blocks(p), _section(f"{mark} by {esc(by)}")]


def _client() -> WebClient:
    return WebClient(token=SLACK_BOT_TOKEN, timeout=10)


def _failed(what: str, incident: str, err: Exception) -> None:
    log_event("slack_error", incident=incident, call=what, error=str(err)[:300])
    print(f"[{incident}] slack: {what} failed ({err.__class__.__name__}), use the terminal")


def post_approval(p: dict) -> dict | None:
    """Post the box and remember where it is (S3 edits it and replies in its thread)."""
    inc = p["incident"]
    try:
        r = _client().chat_postMessage(channel=SLACK_CHANNEL, blocks=approval_blocks(p),
                                       text=f"Approval needed: {esc(inc)}")   # notification text
    except Exception as e:              # noqa: BLE001: Slack must never break the incident
        _failed("post_approval", inc, e)
        return None
    ref = {"channel": r["channel"], "ts": r["ts"]}
    log_event("slack_posted", incident=inc, **ref)
    print(f"[{inc}] slack: approval box posted")
    return ref


def post_escalation(inc: str, outcome: str) -> None:
    """For Variant B this is the only message a human gets, so it is never skipped."""
    try:
        _client().chat_postMessage(
            channel=SLACK_CHANNEL, text=f"Escalated {esc(inc)}",
            blocks=[_section(f":rotating_light: *Escalated: {esc(inc)}*\n{esc(outcome)}\n"
                             "A human has to look at this: no automatic fix is allowed.")])
    except Exception as e:              # noqa: BLE001
        _failed("post_escalation", inc, e)


def find_ref(inc: str) -> dict | None:
    """Where the approval box for `inc` was posted, from var/events.jsonl (latest wins)."""
    posted = [e for e in read_events() if e.get("event") == "slack_posted" and e.get("incident") == inc]
    return {"channel": posted[-1]["channel"], "ts": posted[-1]["ts"]} if posted else None


def post_decision(p: dict, decision: str, by: str, outcome: str) -> None:
    """After resume(): mark the box decided and post the outcome under it. No box, no-op."""
    inc = p["incident"]
    if not (ref := find_ref(inc)):
        return
    try:
        c = _client()
        c.chat_update(channel=ref["channel"], ts=ref["ts"], blocks=decided_blocks(p, decision, by),
                      text=f"{esc(inc)}: {decision} by {esc(by)}")
        c.chat_postMessage(channel=ref["channel"], thread_ts=ref["ts"],
                           text=f"{esc(inc)}: {esc(outcome or 'no outcome recorded')}")
    except Exception as e:              # noqa: BLE001
        _failed("post_decision", inc, e)
