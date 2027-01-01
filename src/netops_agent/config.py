import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
# machine-specific settings (LLM endpoint, keys) live in the gitignored .env;
# real environment variables still win over it
load_dotenv(ROOT / ".env")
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


# LLM (ADR-012): any OpenAI-compatible server
#   Ollama:        http://localhost:11434/v1
#   llama-server:  http://localhost:8080/v1
#   Colab via ngrok: https://<name>.ngrok-free.dev/v1  (set in .env, see .env.example)
LLM_URL = os.getenv("LLM_URL", "http://localhost:11434/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "local")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.5:4b")
# thinking models (qwen3.5): "none" turns hidden reasoning off; measured 2026-12-04:
# "OK" took 5.8 s / 102 tokens with thinking, 0.3 s / 2 tokens without. "" = server default.
LLM_REASONING = os.getenv("LLM_REASONING", "none")

# OpenTelemetry traces -> Phoenix (observability/compose.yml). Opt-in: off unless TRACING=1,
# so a clone without Phoenix running doesn't try to export every span to a dead endpoint.
TRACING = os.getenv("TRACING", "0") == "1"
TRACING_URL = os.getenv("TRACING_URL", "http://localhost:6006/v1/traces")

# Slack approval (ADR-014). Off while SLACK_BOT_TOKEN is empty, so CI and the CLI-only path
# (make approve / make reject) keep working without any Slack setup.
SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN", "")      # xoxb-: posts and updates messages
SLACK_APP_TOKEN = os.getenv("SLACK_APP_TOKEN", "")      # xapp-: Socket Mode connection (S3)
SLACK_CHANNEL = os.getenv("SLACK_CHANNEL", "")
# member IDs allowed to approve; empty means nobody can approve from Slack, never everybody
SLACK_APPROVERS = {u.strip() for u in os.getenv("SLACK_APPROVERS", "").split(",") if u.strip()}
APPROVAL_TTL_MIN = int(os.getenv("APPROVAL_TTL_MIN", "10"))
SLACK_ENABLED = bool(SLACK_BOT_TOKEN)

CHECKPOINTS = VAR / "checkpoints.sqlite"
REPORTS = ROOT / "reports"
BENCH = VAR / "bench.jsonl"
