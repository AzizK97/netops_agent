from netops_agent.fabric.drift import parse

HEALTHY = """
Lines To Delete
===============
router bgp 65012
 no use-underlays-nexthop-weight
exit

Lines To Add
============
service integrated-vtysh-config
"""

DRIFTED = HEALTHY.replace(
    "service integrated-vtysh-config",
    "router bgp 65012\n neighbor eth1 interface remote-as external\nexit\nservice integrated-vtysh-config",
)


def test_healthy_is_clean():
    assert parse(HEALTHY) == ([], [])


def test_missing_neighbor_is_one_add():
    add, delete = parse(DRIFTED)
    assert add == ["router bgp 65012 / neighbor eth1 interface remote-as external"]
    assert delete == []
