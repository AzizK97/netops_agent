"""Scenario 01 fault injection. T0 is written to var/events.jsonl right before the change."""
import random

from netops_agent.fabric.automation import converge
from netops_agent.fabric.device import run, vtysh
from netops_agent.fabric.drift import diff_intended
from netops_agent.events import log_event, read_events
from netops_agent.fabric.inventory import check_port, routers

VARIANTS = {"A1": "neighbor statement removed",
            "A2": "wrong remote-as",
            "B": "TCP/179 dropped by ip6tables"}
WRONG_AS = 65099


def _b_rules(peer: str) -> list[list[str]]:
    return [["INPUT", "-i", peer, "-p", "tcp", "--dport", "179", "-j", "DROP"],
            ["INPUT", "-i", peer, "-p", "tcp", "--sport", "179", "-j", "DROP"]]


def _check(variant: str, node: str, peer: str) -> None:
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r} ({', '.join(VARIANTS)})")
    check_port(node, peer)
    if routers()[node]["role"] != "leaf":
        raise ValueError("Inject on leaves only: the alert then fires on a spine")


def pick_random(variant: str | None = None) -> tuple[str, str, str]:
    leaf = random.choice([n for n, d in routers().items() if d["role"] == "leaf"])
    return (variant or random.choice(list(VARIANTS)), leaf,
            random.choice(routers()[leaf]["fabric_ports"]))


def inject(variant: str, node: str, peer: str = "eth1", mode: str = "manual") -> dict:
    _check(variant, node, peer)
    if (still := open_faults()):
        f = still[0]
        raise RuntimeError(f"{f['variant']} is still open on {f['node']} {f['peer']}, "
                           "run make fault-clear first")
    drift = diff_intended(node)
    if not drift.clean:
        raise RuntimeError(f"{node} already differs from Git, clear it first:\n"
                           + "\n".join(drift.changes))
    asn = routers()[node]["asn"]
    event = log_event("fault_injected", scenario="bgp", variant=variant,
                      node=node, peer=peer, mode=mode)
    if variant == "A1":
        vtysh(node, "configure terminal", f"router bgp {asn}", f"no neighbor {peer}")
    elif variant == "A2":
        vtysh(node, "configure terminal", f"router bgp {asn}",
              f"neighbor {peer} interface remote-as {WRONG_AS}")
    else:
        for rule in _b_rules(peer):
            run(node, ["ip6tables", "-I", *rule])
    return event

def still_present(variant: str, node: str, peer: str) -> bool:
    """Ask the device, not the event log: the agent, the runbook or a human may have fixed it."""
    if variant == "B":
        rules = run(node, ["ip6tables", "-S", "INPUT"])          # raises if the container is down
        return any(f"-i {peer} " in l and " 179 " in l + " " and "-j DROP" in l
                   for l in rules.splitlines())
    return not diff_intended(node).clean                        # A1/A2 are config drift


def clear(variant: str, node: str, peer: str = "eth1") -> dict:
    _check(variant, node, peer)
    if not still_present(variant, node, peer):
        # fixed by someone else (agent apply, runbook, vtysh): nothing to undo, only close the log entry
        return log_event("fault_cleared", scenario="bgp", variant=variant, node=node, peer=peer,
                         already_fixed=True)
    if variant == "B":
        for rule in _b_rules(peer):
            run(node, ["ip6tables", "-D", *rule], check=False)  # already gone is fine
    else:
        ok, _, err = converge(node)
        if not ok:
            raise RuntimeError(err)
    return log_event("fault_cleared", scenario="bgp", variant=variant, node=node, peer=peer)


def open_faults() -> list[dict]:
    open_: dict[tuple, dict] = {}
    for e in read_events():
        key = (e.get("node"), e.get("peer"))
        if e["event"] == "fault_injected":
            open_[key] = e
        elif e["event"] == "fault_cleared":
            open_.pop(key, None)      # None: a manual clear with no matching inject is fine
    return list(open_.values())
