from netops_agent import tools as t
for e in [t.get_bgp_neighbors("leaf2"), t.get_bgp_neighbors("spine1"),
          t.get_link_peer("spine1", "eth2"), t.diff_intended("leaf2"),
          t.query_metrics("bgp_peer_state", "leaf2"), t.query_logs("spine1", "ADJCHANGE")]:
    print(e.summary)
