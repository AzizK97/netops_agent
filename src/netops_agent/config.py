import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB_PREFIX = "clab-data_center"
TOPOLOGY = ROOT / "dc_lab.clab.yml"
NORNIR_CONFIG = ROOT / "nornir_config.yml"

PROM_URL = os.getenv("PROM_URL", "http://localhost:9090")
LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100")
AM_URL = os.getenv("AM_URL", "http://localhost:9093")

EVENTS = ROOT / "eval" / "events.jsonl"
AUDIT = ROOT / "audit" / "incidents.jsonl"

