import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB_NAME = "data_center"
LAB_PREFIX = f"clab-{LAB_NAME}"

LAB = ROOT / "lab"
INVENTORY = LAB / "inventory"
TOPOLOGY = LAB / "topology.clab.yml"
NORNIR_CONFIG = LAB / "nornir.yml"
TEMPLATES = LAB / "templates"
CONFIGS = LAB / "configs"
PROM_TARGETS = ROOT / "observability" / "prometheus" / "targets"

VAR = ROOT / "var"
EVENTS = VAR / "events.jsonl"
AUDIT = VAR / "audit" / "incidents.jsonl"
FIXTURES = ROOT / "tests" / "fixtures"

PROM_URL = os.getenv("PROM_URL", "http://localhost:9090")
LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100")
AM_URL = os.getenv("AM_URL", "http://localhost:9093")

