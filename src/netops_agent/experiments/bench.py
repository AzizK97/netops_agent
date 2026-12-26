"""Offline benchmark: recorded fixtures -> Diagnosis, per model and engine. No lab needed."""
import json
import time
from statistics import median

from netops_agent.config import BENCH, FIXTURES
from netops_agent.events import _append


def load_fixtures() -> list[tuple[str, dict]]:
    return [(p.stem, json.loads(p.read_text())) for p in sorted(FIXTURES.glob("*.json"))]


def one_try(fx: dict, model: str, url: str) -> dict:
    from netops_agent.agent.nodes import diagnose_from   # lazy: only the bench loads LangChain
    start = time.time()
    try:
        d, problems = diagnose_from(fx["scope"], fx["evidence"], [], model=model, url=url)
    except Exception as e:
        return {"ok": False, "valid": False, "s": round(time.time() - start, 1),
                "got": f"{type(e).__name__}: {e}"[:120]}
    exp = fx["expected"]
    right = d["cause"] == exp["cause"] and d["node"] == exp["node"]
    return {"ok": right and not problems, "valid": True, "right": right, "problems": problems,
            "s": round(time.time() - start, 1), "got": f"{d['cause']}@{d['node']}"}


def bench(model: str, url: str, k: int = 3) -> dict:
    from netops_agent.agent.tracing import setup
    setup()  # no-op unless TRACING=1; one trace per diagnose_from() call
    fixtures, tries, passed = load_fixtures(), [], 0
    print(f"== {model} @ {url}, {len(fixtures)} fixtures x {k}")
    for name, fx in fixtures:
        ts = [one_try(fx, model, url) for _ in range(k)]
        passed += all(t["ok"] for t in ts)
        marks = "".join("✓" if t["ok"] else "✗" for t in ts)
        wrong = [t["got"] + (f" {t['problems']}" if t.get("problems") else "") for t in ts if not t["ok"]]
        print(f"  {name:32} {marks}  {[t['s'] for t in ts]}s  {wrong if wrong else ''}", flush=True)
        tries += ts
    lat = [t["s"] for t in tries if t["valid"]]
    summary = {"model": model, "url": url, "k": k, "fixtures": len(fixtures),
               f"pass^{k}": passed,
               "tries_ok": sum(t["ok"] for t in tries), "tries": len(tries),
               "right_but_bad_citations": sum(t.get("right", False) and not t["ok"] for t in tries),
               "valid_json": sum(t["valid"] for t in tries),
               "median_s": median(lat) if lat else None}
    print(summary)
    _append(BENCH, {"ts": round(time.time(), 3), **summary})
    return summary
