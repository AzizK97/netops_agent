import argparse
import os

from .config import ROOT


def main() -> None:
    os.chdir(ROOT)  # nornir_config.yml uses paths relative to the repo root
    p = argparse.ArgumentParser(prog="netops")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fault", help="inject / clear a Scenario 01 fault")
    f.add_argument("action", choices=["inject", "clear"])
    f.add_argument("--variant")
    f.add_argument("--node")
    f.add_argument("--peer", default="eth1")
    f.add_argument("--mode", default="manual")
    f.add_argument("--blind", action="store_true", help="random target, not printed")

    m = sub.add_parser("mark", help="log a manual timeline event, e.g. diagnosed")
    m.add_argument("event")
    m.add_argument("--note", default="")

    sub.add_parser("watch", help="log alert_fired / alert_resolved from Alertmanager")
    v = sub.add_parser("verify", help="BGP + alerts + reachability + drift")
    v.add_argument("--nodes", required=True, help="comma separated")
    sub.add_parser("timeline", help="MTTD / MTTR per run")

    a = p.parse_args()
    match a.cmd:
        case "fault":
            from . import faults
            if a.action == "inject":
                if a.blind:
                    variant, node, peer = faults.pick_random(a.variant)
                    faults.inject(variant, node, peer, a.mode)
                    print("[fault] injected (blind). Timer is running.")
                else:
                    e = faults.inject(a.variant, a.node, a.peer, a.mode)
                    print(f"[fault] {a.node}: {faults.VARIANTS[a.variant]} on {a.peer}  T0={e['ts']}")
            else:
                f_ = faults.last_open_fault() if not a.node else \
                    {"variant": a.variant, "node": a.node, "peer": a.peer}
                if not f_:
                    raise SystemExit("no open fault in eval/events.jsonl")
                faults.clear(f_["variant"], f_["node"], f_["peer"])
                print(f"[fault] cleared {f_['variant']} on {f_['node']} {f_['peer']}")
        case "mark":
            from .events import log_event
            print(log_event(a.event, note=a.note))
        case "watch":
            from .watch import watch
            watch()
        case "verify":
            from .verify import verify
            r = verify(a.nodes.split(","))
            print(("PASSED" if r["passed"] else "FAILED") + f" after {r['elapsed']} s")
            for k, c in r["checks"].items():
                print(f"  {k:13} {'ok' if c['ok'] else c['detail']}")
        case "timeline":
            from .timeline import print_table
            print_table()
