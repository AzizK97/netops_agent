# CLAUDE.md

Self-healing NetOps lab: a containerlab FRR fabric, a Prometheus/Loki/Grafana stack, and a LangGraph agent on a local LLM that handles BGP incidents (alert → evidence → diagnosis → policy → human approval → apply → verify → report). `README.md` covers the lab, the make targets and the known quirks. `make help` lists the targets.

## Working with the user

The user is learning by building this and writes most code by hand.
- Default to explaining: give the root cause, the concept behind it and repo-specific next steps, then let the user type the change. Write or edit code yourself only when the user asks for it.
- When debugging, read the user's actual file, walk the traceback to the root cause, give the minimal fix and point out sibling bugs in the same file.

## Safety invariant (hard rule)

The LLM is read-only. It proposes `restore_intended` or `escalate` and nothing else. Every write goes through `incident/policy.py` → human `make approve` → `incident/apply.py` (Nornir, from the rendered intended config). Keep agent tools in `incident/tools.py` read-only, and keep the inventory out of the agent's reach.

## Plans and decisions live in the Obsidian vault

`/home/azizk/Work/ObsidianVaults/netops-agent-lab-vault/`. Read it before proposing next steps or design changes:
- `01 Project/Finish Plan.md`: the ordered remaining work. It overrides the Milestone 4 guide where they differ.
- `08 Portfolio/README Target.md`: the agent spec (graph, state, models, policy, eval).
- `06 Decisions/`: the ADRs. ADR-013: there are no manual baselines; measure script mode vs agent mode only. Don't propose manual runs.

The vault checkboxes can lag behind the repo, so check the code first.

## Long runs

`make eval` and `make bench` against the live LLM take tens of minutes (a 4B model, partly on CPU, on a 4 GB GPU). Before starting one, tell the user how long it will take. Run it in the background rather than blocking the chat. Results are only meaningful on AC power, because on battery LLM calls are 5–10× slower.

## Tests

`make unit` runs pytest. Tests marked `lab` need the running lab and observability stack. Without them, use `uv run pytest -m "not lab"`.

## Gotchas not in the README

- FRR `frr-reload` sometimes needs two passes (re-adding a neighbor also re-executes `bgp deterministic-med`). Use `fabric/automation.converge()` instead of a single push.
- Variant B blocks BGP with `ip6tables`, because peering is unnumbered over IPv6 link-local. The FRR image has no `iptables`.
- `verify` ignores look-back alerts like `BGPSessionFlapping`. The eval skips ports that were broken less than 10 minutes ago, for the same reason.
- `src/netops_agent/tools.py` and the top-level `models.py` are the user's older flat versions, superseded by `incident/`. Ask before deleting them.
