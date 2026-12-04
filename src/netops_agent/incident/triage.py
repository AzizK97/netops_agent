"""Alerts -> incident scope: deduplicated alerts, the routers involved, both ends of each link."""
import re

from netops_agent.fabric.inventory import link_peer, routers
from netops_agent.telemetry.clients import active_alerts

FABRIC = re.compile(r"^(BGPSession.*|FabricLinkDown|BGPNoPrefixesReceived)$")


def fabric_alerts() -> list[dict]:
    return [a for a in active_alerts() if FABRIC.match(a["labels"].get("alertname", ""))]


def triage(alerts: list[dict]) -> dict:
    uniq = {a.get("fingerprint") or str(sorted(a["labels"].items())): a for a in alerts}
    nodes, links, short = set(), set(), []
    for a in uniq.values():
        l = a["labels"]
        node, iface = l.get("node"), l.get("peer") or l.get("interface") or l.get("device")
        short.append(f"{l.get('alertname')} node={node} peer={iface} severity={l.get('severity')}")
        if node not in routers():
            continue
        nodes.add(node)
        if iface and (other := link_peer(node, iface)):
            nodes.add(other[0])
            links.add(tuple(sorted([(node, iface), other])))
    return {"alerts": sorted(short), "nodes": sorted(nodes),
            "links": [[list(a), list(b)] for a, b in sorted(links)]}
