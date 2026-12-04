import time
import httpx
from netops_agent.config import AM_URL, LOKI_URL, PROM_URL

def prom_query(promql: str) -> list[dict]:
    r = httpx.get(f"{PROM_URL}/api/v1/query", params={"query": promql}, timeout=10)
    r.raise_for_status()
    return r.json()["data"]["result"]

def loki_query(logql: str, minutes: int = 15, limit: int = 30) -> list[tuple[int, dict, str]]:
    end = time.time_ns()
    r = httpx.get(f"{LOKI_URL}/loki/api/v1/query_range", timeout=10, params={
        "query": logql, "start": end - minutes * 60 * 10**9, "end": end,
        "limit": limit, "direction": "backward"})
    r.raise_for_status()
    rows = [(int(ts), s["stream"], line)
            for s in r.json()["data"]["result"] for ts, line in s["values"]]
    return sorted(rows, key=lambda r: r[0])   # oldest first; dicts are not comparable

def active_alerts() -> list[dict]:
    r = httpx.get(f"{AM_URL}/api/v2/alerts", params={"active": "true"}, timeout=10)
    r.raise_for_status()
    return r.json()
