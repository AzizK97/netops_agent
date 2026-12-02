from collections import defaultdict
from statistics import median

from netops_agent.events import read_events


def runs(events: list[dict]) -> list[dict]:
    out, cur = [], None
    for e in events:
        if e["event"] == "fault_injected":
            cur = {**{k: e.get(k) for k in ("variant", "node", "peer", "mode")},
                   "t0": e["ts"], "events": []}
            out.append(cur)
        elif cur:
            cur["events"].append(e)
    return out


def _first(run: dict, name: str) -> float | None:
    return next((round(e["ts"] - run["t0"], 1) for e in run["events"] if e["event"] == name), None)


def metrics(run: dict) -> dict:
    return {"mttd": _first(run, "alert_fired"), "ttdiag": _first(run, "diagnosed"),
            "mttr": _first(run, "verified")}


def _stat(values):
    v = [x for x in values if x is not None]
    return f"{median(v):.1f} ({min(v):.1f}–{max(v):.1f}) n={len(v)}" if v else "–"


def print_table() -> None:
    groups = defaultdict(list)
    print(f"{'variant':7} {'mode':7} {'target':12} {'MTTD':>6} {'TTDiag':>7} {'MTTR':>6}")
    for r in runs(read_events()):
        m = metrics(r)
        groups[(r["variant"], r["mode"])].append(m)
        print(f"{r['variant']:7} {r['mode']:7} {r['node']+'/'+r['peer']:12} "
              + " ".join(f"{str(m[k] if m[k] is not None else '–'):>6}" for k in ("mttd", "ttdiag", "mttr")))
    print("\nmedian (range)")
    for (variant, mode), ms in sorted(groups.items()):
        print(f"{variant:4} {mode:7} MTTD {_stat(m['mttd'] for m in ms):24} "
              f"TTDiag {_stat(m['ttdiag'] for m in ms):24} MTTR {_stat(m['mttr'] for m in ms)}")