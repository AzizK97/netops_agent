import argparse
import os

from netops_agent.config import ROOT


def main() -> None:
    os.chdir(ROOT)  # lab/nornir.yml uses paths relative to the repo root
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
    sub.add_parser("render", help="lab/inventory + templates -> lab/configs/")
    ps = sub.add_parser("push", help="diff rendered configs vs running (default) or apply")
    ps.add_argument("--apply", action="store_true")
    ps.add_argument("--node", help="limit to one router")
    sub.add_parser("targets", help="write Prometheus targets from the inventory")
    rb = sub.add_parser("runbook", help="deterministic script mode on the firing fabric alerts")
    rb.add_argument("--auto-approve", action="store_true")
    ag = sub.add_parser("agent", help="LangGraph agent: run on firing alerts, or approve/reject")
    ag.add_argument("action", choices=["run", "approve", "reject"])
    ag.add_argument("incident", nargs="?")
    ag.add_argument("--auto-approve", action="store_true")
    ag.add_argument("--reason", default="")
    e = sub.add_parser("eval", help="inject -> wait for alert -> mode -> clear, RUNS times")
    e.add_argument("--variant", required=True)
    e.add_argument("--mode", choices=["script", "agent"], required=True)
    e.add_argument("--runs", type=int, default=5)
    e.add_argument("--node")
    e.add_argument("--peer")
    b = sub.add_parser("bench", help="offline LLM benchmark on tests/fixtures")
    b.add_argument("--model")
    b.add_argument("--url")
    b.add_argument("-k", type=int, default=3)

    a = p.parse_args()
    match a.cmd:
        case "fault":
            from netops_agent.experiments import faults
            if a.action == "inject":
                if a.blind:
                    variant, node, peer = faults.pick_random(a.variant)
                    faults.inject(variant, node, peer, a.mode)
                    print("[fault] injected (blind). Timer is running.")
                else:
                    e = faults.inject(a.variant, a.node, a.peer, a.mode)
                    print(f"[fault] {a.node}: {faults.VARIANTS[a.variant]} on {a.peer}  T0={e['ts']}")
            else:
                targets = ([{"variant": a.variant, "node": a.node, "peer": a.peer}]
                           if a.node else faults.open_faults())
                if not targets:
                    raise SystemExit("no open fault in var/events.jsonl")
                for f_ in targets:
                    e = faults.clear(f_["variant"], f_["node"], f_["peer"])
                    what = ("already fixed on the device (agent/runbook?), log entry closed"
                            if e.get("already_fixed") else "cleared")
                    print(f"[fault] {f_['variant']} on {f_['node']} {f_['peer']}: {what}")
        case "mark":
            from netops_agent.events import log_event
            print(log_event(a.event, note=a.note))
        case "watch":
            from netops_agent.telemetry.watch import watch
            watch()
        case "verify":
            from netops_agent.incident.verify import verify
            r = verify(a.nodes.split(","))
            print(("PASSED" if r["passed"] else "FAILED") + f" after {r['elapsed']} s")
            for k, c in r["checks"].items():
                print(f"  {k:13} {'ok' if c['ok'] else c['detail']}")
        case "timeline":
            from netops_agent.experiments.timeline import print_table
            print_table()
        case "render" | "push":
            from nornir_utils.plugins.functions import print_result
            from netops_agent.fabric import automation
            r = automation.render() if a.cmd == "render" else \
                automation.reload(a.node, apply=a.apply)
            print_result(r)
            if r.failed:
                raise SystemExit(1)
        case "runbook":
            from netops_agent.incident.runbook import run
            run(auto_approve=a.auto_approve)
        case "agent":
            from netops_agent.agent import run as agent
            if a.action == "run":
                agent.run(auto_approve=a.auto_approve)
            else:
                if not a.incident:
                    raise SystemExit("usage: netops agent approve|reject INC")
                agent.resume(a.incident, "approve" if a.action == "approve" else "reject", a.reason)
        case "eval":
            from netops_agent.experiments import evalrun
            if a.node:
                evalrun.run_once(a.variant, a.mode, a.node, a.peer)
            else:
                evalrun.run(a.variant, a.mode, a.runs)
        case "bench":
            from netops_agent.config import LLM_MODEL, LLM_URL
            from netops_agent.experiments.bench import bench
            bench(a.model or LLM_MODEL, a.url or LLM_URL, a.k)
        case "targets":
            from netops_agent.fabric.targets import render_targets
            for p in render_targets():
                print(f"{p.relative_to(ROOT)} written")
