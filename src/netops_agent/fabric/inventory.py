from functools import cache
import yaml
from nornir import InitNornir
from netops_agent.config import NORNIR_CONFIG, TOPOLOGY, INVENTORY

class UnknownNode(ValueError): pass

@cache
def nornir():
    return InitNornir(config_file=str(NORNIR_CONFIG), inventory={
        "plugin": "SimpleInventory",
        "options": {"host_file": str(INVENTORY / "hosts.yml"),
                    "group_file": str(INVENTORY / "groups.yml"),
                    "defaults_file": str(INVENTORY / "defaults.yml")}
    })

def routers() -> dict[str, dict]:
    return {n: dict(h.items()) for n, h in nornir().inventory.hosts.items()}

def check_node(node: str) -> str:
    if node not in routers():
        raise UnknownNode(f"Unknown node {node!r}")
    return node

def check_port(node: str, port: str) -> str:
    if port not in routers()[check_node(node)]["fabric_ports"]:
        raise UnknownNode(f"{port!r} is not a fabric port of {node}")
    return port

def link_peer(node: str, interface: str) -> tuple[str, str] | None:
    return cabling().get((node, interface))      # ("leaf2","eth1") -> ("spine1","eth2") 

@cache
def cabling() -> dict[tuple, tuple]:
    peers = {}
    for link in yaml.safe_load(TOPOLOGY.read_text())["topology"]["links"]:
        a, b = (tuple(ep.split(":", 1)) for ep in link["endpoints"])
        peers[a], peers[b] = b, a
    return peers

