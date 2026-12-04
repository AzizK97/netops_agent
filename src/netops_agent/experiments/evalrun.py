"""make eval: healthy? -> inject -> wait for the alert -> hand it to a mode -> always clear."""
import random
import time

from netops_agent.events import log_event, read_events
from netops_agent.experiments import faults
from netops_agent.fabric.inventory import routers
from netops_agent.incident.triage import fabric_alerts
from netops_agent.incident.verify import verify


def wait_for_alerts(timeout=180, interval=1.0, settle=8) -> list[dict]:
    start = time.time()
    while time.time() - start < timeout:
        if alerts := fabric_alerts():
            a = alerts[0]["labels"]
            log_event("alert_fired", source="eval", alertname=a.get("alertname"),
                      node=a.get("node"), peer=a.get("peer"))
            time.sleep(settle)              # let the second alert of the pair arrive (A2/B, A1 missing)
            return fabric_alerts()
        time.sleep(interval)
    raise TimeoutError("no fabric alert within timeout")


COOLDOWN = 600   # s: BGPSessionFlapping fires on >= 3 resets of one session within 10 min


def fresh_targets(events: list[dict], candidates: list[tuple[str, str]], now: float,
                  cooldown: float = COOLDOWN) -> list[tuple[str, str]]:
    """Leaf ports not broken in the last `cooldown` seconds, so the eval doesn't cause the
    flapping it then measures."""
    recent = {(e["node"], e["peer"]) for e in events
              if e["event"] == "fault_injected" and now - e["ts"] < cooldown}
    return [c for c in candidates if c not in recent]


def pick_target(wait: bool = True) -> tuple[str, str]:
    candidates = [(n, p) for n, d in sorted(routers().items()) if d["role"] == "leaf"
                  for p in d["fabric_ports"]]
    while True:
        if fresh := fresh_targets(read_events(), candidates, time.time()):
            return random.choice(fresh)
        if not wait:
            raise RuntimeError("every leaf port was broken in the last 10 min")
        print("[eval] all targets cooling down, waiting 30 s")
        time.sleep(30)


def run_once(variant: str, mode: str, node: str | None = None, peer: str | None = None,
             auto_approve: bool = True) -> dict:
    if not verify(sorted(routers()), timeout=600, log=False)["passed"]:
        raise SystemExit("fabric not healthy, fix it before evaluating")
    if node is None:
        node, peer = pick_target()
    peer = peer or "eth1"
    print(f"--- {variant} {mode} on {node}/{peer}")
    faults.inject(variant, node, peer, mode=mode)
    try:
        alerts = wait_for_alerts()
        if mode == "script":
            from netops_agent.incident.runbook import run as script
            return script(alerts, auto_approve=auto_approve)
        from netops_agent.agent.run import run as agent
        return {"incident_id": agent(alerts, auto_approve=auto_approve)}
    finally:
        if auto_approve:
            faults.clear(variant, node, peer)


def run(variant: str, mode: str, runs: int) -> None:
    for i in range(1, runs + 1):
        print(f"=== run {i}/{runs}")
        run_once(variant, mode)
