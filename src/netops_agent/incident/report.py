"""Markdown incident report built from state and the event log, never from LLM prose."""
from datetime import datetime

from netops_agent.config import REPORTS
from netops_agent.events import read_events


def _t0(before: float) -> float | None:
    t0 = None
    for e in read_events():
        if e["event"] == "fault_injected" and e["ts"] <= before:
            t0 = e["ts"]
    return t0


def write(state: dict) -> str:
    inc, tl = state["incident_id"], state.get("timeline", [])
    t0 = _t0(tl[0]["ts"]) if tl else None
    L = [f"# Incident {inc}", "", f"**Outcome:** {state.get('outcome', '?')}", ""]
    if d := state.get("diagnosis"):
        L += ["## Root cause", f"**{d['cause']}** on `{d['node']}` peer `{d.get('peer')}` "
              f"(confidence {d['confidence']:.2f})", "", d["summary"], "",
              f"Cited evidence: {', '.join(d['evidence']) or '-'}", ""]
    L += ["## Evidence"] + [f"- **{e['id']}** `{e['tool']}({e['args']})`: {e['summary']}"
                            for e in state.get("evidence", [])] + [""]
    if p := state.get("proposal"):
        L += ["## Proposal", f"`{p['action']}` on `{p['node']}`: {p['rationale']}", ""]
    if p := state.get("policy"):
        L += ["## Change", "```diff", *(p.get("changes") or ["(none)"]), "```",
              "Policy: " + ("allowed" if p["allowed"] else "DENIED: " + "; ".join(p["reasons"])), ""]
    if a := state.get("approval"):
        L += [f"Approval: **{a['decision']}** by `{a['by']}` {a.get('reason', '')}", ""]
    if v := state.get("verification"):
        L += ["## Verification", f"passed={v['passed']} after {v['elapsed']} s"] + \
             [f"- {k}: {'ok' if c['ok'] else c['detail']}" for k, c in v["checks"].items()] + [""]
    L += ["## Timeline", "| T+ (s) | event | details |", "|---|---|---|"]
    for e in tl:
        rel = f"{e['ts'] - t0:.1f}" if t0 else datetime.fromtimestamp(e["ts"]).strftime("%T")
        extra = {k: v for k, v in e.items() if k not in ("ts", "event", "incident")}
        L.append(f"| {rel} | {e['event']} | {extra} |")
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{inc}.md"
    path.write_text("\n".join(L) + "\n")
    return str(path)
