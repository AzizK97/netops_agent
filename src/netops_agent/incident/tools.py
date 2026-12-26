"""Read-only evidence tools. Fixed commands/queries, validated parameters, Evidence out.

No LangChain imports here on purpose: the agent wraps these functions (agent/llm_tools.py),
and an MCP server could wrap the same functions later.
"""
import json
import re
from string import Template

from netops_agent.fabric import drift
from netops_agent.fabric.device import run, vtysh
from netops_agent.fabric.inventory import check_node, check_port, link_peer, routers
from netops_agent.incident.models import Evidence
from netops_agent.telemetry.clients import loki_query, prom_query

QUERIES = {
    "bgp_peer_state":        'frr_bgp_peer_state{node="$node"}',            # 1 = Established
    "bgp_peer_uptime":       'frr_bgp_peer_uptime_seconds{node="$node"}',
    "bgp_prefixes_rx":       'frr_bgp_peer_prefixes_received_count_total{node="$node"}',
    "bgp_state_changes_15m": 'changes(frr_bgp_peer_state{node="$node"}[15m])',
    "interface_up":          'node_network_up{node="$node", device=~"eth[1-4]"}',
    "interface_errors_5m":   'increase(node_network_receive_errs_total{node="$node", device=~"eth[1-4]"}[5m])',
    "firing_alerts":         'ALERTS{alertstate="firing", node="$node"}',
}
LOG_MATCH = {"ADJCHANGE": "%ADJCHANGE", "NOTIFICATION": "%NOTIFICATION", "all": ""}
IFACE = re.compile(r"^(eth\d{1,2}|br0|lo)$")
KEEP = ("bgpState", "remoteAs", "localAs", "hostname", "lastResetDueTo", "lastResetCode",
        "connectionsEstablished", "connectionsDropped")


def _ev(tool, args, summary, data=None, ok=True) -> Evidence:
    return Evidence(tool=tool, args=args, summary=summary, data=data, ok=ok)


def query_metrics(query: str, node: str) -> Evidence:
    check_node(node)
    if query not in QUERIES:
        raise ValueError(f"unknown query {query!r} ({', '.join(QUERIES)})")
    rows = prom_query(Template(QUERIES[query]).substitute(node=node))
    vals = sorted(f"{r['metric'].get('peer') or r['metric'].get('device') or r['metric'].get('alertname')}"
                  f"={r['value'][1]}" for r in rows)
    summary = f"{query} on {node}: " + (", ".join(vals) if vals else "no series (metric absent)")
    return _ev("query_metrics", {"query": query, "node": node}, summary, rows)


def query_logs(node: str, match: str = "all", minutes: int = 15) -> Evidence:
    check_node(node)
    if match not in LOG_MATCH:
        raise ValueError(f"unknown match {match!r} ({', '.join(LOG_MATCH)})")
    minutes = max(1, min(int(minutes), 60))
    logql = f'{{job="frr", node="{node}"}}' + (f' |= "{LOG_MATCH[match]}"' if LOG_MATCH[match] else "")
    lines = [line.strip()[:220] for _, _, line in loki_query(logql, minutes=minutes, limit=30)]
    return _ev("query_logs", {"node": node, "match": match, "minutes": minutes},
               f"{len(lines)} {match} log lines on {node} in the last {minutes} min", lines)


def get_bgp_neighbors(node: str) -> Evidence:
    check_node(node)
    af = json.loads(vtysh(node, "show bgp summary json")).get("ipv4Unicast", {})
    peers = {p: {k: v.get(k) for k in ("hostname", "remoteAs", "state", "pfxRcd")}
             for p, v in af.get("peers", {}).items()}
    expected = routers()[node]["fabric_ports"]
    missing = [p for p in expected if p not in peers]
    summary = (f"{node} AS{af.get('as')}: "
               + "; ".join(f"{p}({d['hostname'] or '?'}) remoteAs={d['remoteAs']} {d['state']} pfx={d['pfxRcd']}"
                           for p, d in sorted(peers.items()))
               + (f". Fabric ports with NO BGP neighbor configured: {', '.join(missing)}" if missing else ""))
    return _ev("get_bgp_neighbors", {"node": node}, summary,
               {"peers": peers, "expected": expected, "missing": missing})


def get_bgp_neighbor(node: str, peer: str) -> Evidence:
    check_port(node, peer)
    raw = json.loads(vtysh(node, f"show bgp neighbors {peer} json"))
    v = raw.get(peer, {})
    if "bgpState" not in v:
        return _ev("get_bgp_neighbor", {"node": node, "peer": peer},
                   f"{node}: no BGP neighbor configured on {peer}", {"configured": False})
    data = {k: v.get(k) for k in KEEP if k in v}
    data |= {k: v[k] for k in v if k.startswith(("lastNotification", "lastError"))}
    return _ev("get_bgp_neighbor", {"node": node, "peer": peer},
               f"{node} {peer}: " + ", ".join(f"{k}={val}" for k, val in data.items()),
               {"configured": True, **data})


def get_interface(node: str, interface: str) -> Evidence:
    check_node(node)
    if not IFACE.match(interface):
        raise ValueError(f"invalid interface name {interface!r}")
    link = json.loads(run(node, ["ip", "-j", "link", "show", "dev", interface]))[0]
    data = {"operstate": link.get("operstate"), "mtu": link.get("mtu"), "flags": link.get("flags")}
    return _ev("get_interface", {"node": node, "interface": interface},
               f"{node} {interface}: operstate={data['operstate']} mtu={data['mtu']}", data)


def get_link_peer(node: str, interface: str) -> Evidence:
    check_node(node)
    peer = link_peer(node, interface)
    summary = (f"{node} {interface} is cabled to {peer[0]} {peer[1]}" if peer
               else f"{node} {interface} has no cable in the topology")
    return _ev("get_link_peer", {"node": node, "interface": interface}, summary, peer)


def diff_intended(node: str) -> Evidence:
    d = drift.diff_intended(node)
    summary = (f"{node}: DiffIntended clean, running config matches Git (no drift)" if d.clean
               else f"{node}: DiffIntended NOT clean, running config differs from Git (drift): "
               + " | ".join(d.changes))
    return _ev("diff_intended", {"node": node}, summary, {"clean": d.clean, "changes": d.changes})


def get_packet_filters(node: str) -> Evidence:
    check_node(node)
    rules = []
    for binary in ("ip6tables", "iptables"):
        out = run(node, [binary, "-S", "INPUT"], check=False)
        rules += [f"{binary} {r}" for r in out.splitlines() if r and not r.startswith("-P")]
    bgp = [r for r in rules if "179" in r]
    summary = (f"{node}: {len(rules)} INPUT filter rules"
               + (f", touching BGP (179): {' | '.join(bgp)}" if bgp else ", none touch BGP"))
    return _ev("get_packet_filters", {"node": node}, summary, {"rules": rules, "bgp_rules": bgp})
