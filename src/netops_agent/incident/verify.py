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


def _alerts(nodes):
    firing = [f"{a['labels'].get('alertname')}@{a['labels'].get('node')}"
              for a in active_alerts() if a["labels"].get("node") in nodes]
    return {"ok": not firing, "detail": firing}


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
