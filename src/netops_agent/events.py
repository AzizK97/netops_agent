import json, time
from netops_agent.config import AUDIT, EVENTS

def _append(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    return rec

def log_event(event, **fields):
    return _append(
        EVENTS, 
        {
            "ts": round(time.time(), 3),
            "event": event, **fields
        })

def audit(event, **fields):
    return _append(
        AUDIT, 
        {
            "ts": round(time.time(), 3),
            "event": event, **fields
        })

def read_events(path=EVENTS):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []
