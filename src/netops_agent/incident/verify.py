import subprocess
import time

from netops_agent.config import LAB
from netops_agent.events import log_event
from netops_agent.fabric.drift import diff_intended
from netops_agent.fabric.inventory import check_node, routers
from netops_agent.telemetry.clients import active_alerts, prom_query


def _bgp(nodes):
    bad = []
    for n in nodes:
        want = len(routers()[n]["fabric_ports"])
        res = prom_query(f'count(frr_bgp_peer_state{{node="{n}"}} == 1)')
        got = int(float(res[0]["value"][1])) if res else 0   # count() of nothing = empty result
        if got != want:
            bad.append(f"{n}: {got}/{want} Established")
    return {"ok": not bad, "detail": bad}


# Alerts about the PAST, not the current state: BGPSessionFlapping is resets(...[10m]) >= 3, so it
# keeps firing for up to 10 min after a correct fix. Counting it made verify fail on healthy
# sessions during the 2026-12-04 eval. Reported in the detail, but not a failure.
LOOKBACK_ALERTS = {"BGPSessionFlapping"}


def _alerts(nodes):
    scoped = [a for a in active_alerts() if a["labels"].get("node") in nodes]
    firing = [f"{a['labels'].get('alertname')}@{a['labels'].get('node')}" for a in scoped
              if a["labels"].get("alertname") not in LOOKBACK_ALERTS]
    lookback = [f"{a['labels'].get('alertname')}@{a['labels'].get('node')} (look-back, ignored)"
                for a in scoped if a["labels"].get("alertname") in LOOKBACK_ALERTS]
    return {"ok": not firing, "detail": firing + lookback}


def _drift(nodes):
    bad = [n for n in nodes if not diff_intended(n).clean]
    return {"ok": not bad, "detail": bad}


def _reachability():
    p = subprocess.run([str(LAB / "reachability.sh")],
                       capture_output=True, text=True, timeout=120)
    return {"ok": p.returncode == 0, "detail": p.stdout.strip().splitlines()[-6:]}


def verify(nodes: list[str], timeout: float = 90, interval: float = 5, log: bool = True) -> dict:
    nodes = [check_node(n) for n in nodes]
    start = time.time()
    while True:
        checks = {"bgp": _bgp(nodes), "alerts": _alerts(nodes), "drift": _drift(nodes)}
        if all(c["ok"] for c in checks.values()):        # slow check only when the rest pass
            checks["reachability"] = _reachability()
        passed = len(checks) == 4 and all(c["ok"] for c in checks.values())
        if passed or time.time() - start > timeout:
            break
        time.sleep(interval)
    result = {"passed": passed, "elapsed": round(time.time() - start, 1), "checks": checks}
    if log:
        log_event("verified" if passed else "verify_failed", nodes=nodes, elapsed=result["elapsed"])
    return result
