"""restore_intended: the only write. Never bound to the LLM, only called after approval."""
from netops_agent.events import audit, log_event
from netops_agent.fabric.automation import converge, render
from netops_agent.fabric.drift import diff_intended
from netops_agent.fabric.inventory import check_node


def restore_intended(node: str, approved_sha: str, incident: str) -> dict:
    check_node(node)
    render(node)
    before = diff_intended(node)
    if before.sha != approved_sha:
        audit("apply_refused", incident=incident, node=node, reason="diff changed since approval",
              approved_sha=approved_sha, current_sha=before.sha)
        return {"ok": False, "reason": "diff changed since approval"}
    ok, passes, err = converge(node)
    audit("applied" if ok else "apply_failed", incident=incident, node=node, diff_sha=before.sha,
          passes=passes)
    log_event("applied", incident=incident, node=node, ok=ok, passes=passes)
    return {"ok": ok, "diff_sha": before.sha, "passes": passes, "reason": err}
