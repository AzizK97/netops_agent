import time
import httpx

from netops_agent.events import log_event
from netops_agent.telemetry.clients import active_alerts


def _fields(alert: dict) -> dict:
    l = alert["labels"]
    return {"alertname": l.get("alertname"), "node": l.get("node"),
            "peer": l.get("peer") or l.get("interface") or l.get("device"),
            "fingerprint": alert["fingerprint"]}


def watch(interval: float = 1.0) -> None:
    seen: dict[str, dict] = {}
    print("[watch] polling Alertmanager, Ctrl-C to stop")
    while True:
        try:
            current = {a["fingerprint"]: a for a in active_alerts()}
        except httpx.HTTPError as e:
            print(f"[watch] {e}")
            time.sleep(interval)
            continue
        for fp in current.keys() - seen.keys():          # new since last poll
            e = log_event("alert_fired", **_fields(current[fp]))
            print(f"[watch] FIRED    {e['alertname']} {e['node']} {e['peer']}")
        for fp in seen.keys() - current.keys():          # gone since last poll
            e = log_event("alert_resolved", **_fields(seen[fp]))
            print(f"[watch] resolved {e['alertname']} {e['node']} {e['peer']}")
        seen = current
        time.sleep(interval)