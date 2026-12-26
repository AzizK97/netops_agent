# NetOps Agent — Data Center Fabric Lab

A containerized **spine–leaf data center fabric** built with [containerlab](https://containerlab.dev) and [FRRouting](https://frrouting.org), whose router configs are generated from a single source of truth with **Nornir + Jinja2** and pushed to the live routers. An **observability stack** (Prometheus, Grafana, Loki, Alloy, Alertmanager) collects metrics and logs from every router and raises alerts, and a Python package (`netops`) drives the automation and the health checks.

> **Current state:** the fabric deploys, routes end to end and passes the reachability test. Render/diff/push automation works for all 6 routers through the `netops` CLI. Every router exports BGP and interface metrics plus its FRR logs, Prometheus evaluates BGP, interface and monitoring alert rules, and a provisioned Grafana dashboard shows fabric health, BGP state, link traffic and logs on one screen. `make watch` records alerts as they fire and resolve, and `make verify` checks in one command that a set of routers is healthy. A fault-injection toolkit breaks BGP sessions in three reproducible ways, and every injection, alert, diagnosis and verification lands on one timeline from which MTTD and MTTR are computed.

---

## Table of Contents

1. [What's in the lab](#whats-in-the-lab)
2. [Repository layout](#repository-layout)
3. [Prerequisites](#prerequisites)
4. [Quick start](#quick-start)
5. [The `netops` CLI](#the-netops-cli)
6. [Config automation workflow](#config-automation-workflow)
7. [Observability](#observability)
8. [Alerts and health checks](#alerts-and-health-checks)
9. [Fault injection and experiments](#fault-injection-and-experiments)
10. [Make targets](#make-targets)
11. [Verifying the fabric](#verifying-the-fabric)
12. [Known quirks](#known-quirks)
13. [Teardown](#teardown)

---

## What's in the lab

### Topology

```mermaid
graph TD
  S1["spine1<br/>AS 65000"] & S2["spine2<br/>AS 65000"] --- L1["leaf1<br/>AS 65011"] & L2["leaf2<br/>AS 65012"] & L3["leaf3<br/>AS 65013"] & L4["leaf4<br/>AS 65014"]
  L1 --- H1[host1] & H5[host5]
  L2 --- H2[host2]
  L3 --- H3[host3] & H4[host4]
  L4 --- H6[host6]
```

Each leaf uses `eth1` → spine1 and `eth2` → spine2. Spines use `eth1..eth4` → leaf1..leaf4. Hosts sit on leaf ports `eth3`/`eth4`.

### Addressing and ASNs

| Node   | Role  | ASN   | Loopback   | Host gateway            | Attached hosts                         |
|--------|-------|-------|------------|-------------------------|----------------------------------------|
| spine1 | spine | 65000 | 10.0.0.1   | —                       | —                                      |
| spine2 | spine | 65000 | 10.0.0.2   | —                       | —                                      |
| leaf1  | leaf  | 65011 | 10.0.0.11  | `br0` 192.168.1.1/24    | host1 `.1.10`, host5 `.1.11` (bridged) |
| leaf2  | leaf  | 65012 | 10.0.0.12  | `eth3` 192.168.2.1/24   | host2 `.2.10`                          |
| leaf3  | leaf  | 65013 | 10.0.0.13  | `br0` 192.168.3.1/24    | host3 `.3.10`, host4 `.3.11` (bridged) |
| leaf4  | leaf  | 65014 | 10.0.0.14  | `eth3` 192.168.4.1/24   | host6 `.4.10`                          |

### Routing design

- **eBGP unnumbered** on every fabric link (`neighbor ethX interface remote-as external`) — no point-to-point IPs to manage. Sessions run over IPv6 link-local addresses.
- Each leaf has its own ASN; both spines share AS 65000 (standard RFC 7938 layout).
- **ECMP**: `maximum-paths 4`, plus `bgp bestpath as-path multipath-relax` on leaves so they load-share across both spines. Every remote host subnet is learned through both spines, so losing one leaf–spine session reroutes traffic through the other spine instead of cutting it.
- `redistribute connected` advertises loopbacks and host subnets.
- Only `zebra` and `bgpd` are enabled (see `lab/daemons`).

### Images

| Nodes            | Image                          |
|------------------|--------------------------------|
| spines, leaves   | `netops-frr:10.7.1` (built locally from `lab/Dockerfile.frr`: `quay.io/frrouting/frr:10.7.1` + tcpdump, iptables, ip6tables) |
| hosts            | `alpine:latest`                |

Observability images are pinned in `observability/compose.yml`: Prometheus v3.15.0, Alertmanager v0.34.1, Loki 3.7.8, Alloy v1.21.0, Grafana 13.2.4. The exporters run as binaries inside the routers: `frr_exporter` 1.12.0 and `node_exporter` 1.12.1 (versions set in the `Makefile`).

---

## Repository layout

Everything that defines the network lives in `lab/`, the code lives in the `netops_agent` package, and runtime state goes in the git-ignored `var/`.

```
.
├── lab/                        # the network: everything containerlab and Nornir need
│   ├── topology.clab.yml       #   containerlab topology (nodes, links, host IPs, bridges, exporters)
│   ├── daemons                 #   FRR daemons file, bind-mounted into every router
│   ├── nornir.yml              #   Nornir settings (inventory paths, threaded runner)
│   ├── inventory/              #   Nornir SimpleInventory = source of truth
│   │   ├── hosts.yml           #     per-router data: asn, loopback, fabric_ports, gateway
│   │   ├── groups.yml          #     spines / leaves → role
│   │   └── defaults.yml        #     shared data: maximum_paths
│   ├── templates/frr.conf.j2   #   Jinja2 template used to generate configs/
│   ├── configs/                #   GENERATED FRR configs, bind-mounted read-only as /etc/frr/frr.conf
│   ├── reachability.sh         #   host-to-host ping matrix (exit 1 on any failure)
│   ├── bin/                    #   exporter binaries, downloaded by `make exporters` (git-ignored)
│   ├── logs/<node>/            #   FRR log files, bind-mounted from each router (git-ignored)
│   └── clab-data_center/       #   created by containerlab at deploy time (git-ignored)
├── observability/              # monitoring stack (docker compose)
│   ├── compose.yml             #   Prometheus, Alertmanager, Loki, Alloy, Grafana on the clab network
│   ├── prometheus/             #   prometheus.yml, rules/fabric.yml, targets/ (GENERATED by `netops targets`)
│   ├── alertmanager/           #   alertmanager.yml, secrets/ (git-ignored)
│   ├── alloy/config.alloy      #   tails lab/logs/<node>/frr.log and ships it to Loki
│   └── grafana/                #   provisioning/ (datasources, dashboard provider) + dashboards/fabric.json
├── src/netops_agent/           # Python package, installed with the `netops` command
│   ├── cli.py                  #   `netops` entry point
│   ├── config.py               #   every path and URL in one place
│   ├── events.py               #   append-only JSONL event log (var/events.jsonl)
│   ├── fabric/                 #   source of truth + the only door into the routers
│   │   ├── inventory.py        #     routers, node/port validation, cabling from the topology
│   │   ├── device.py           #     `docker exec` / `vtysh` wrapper
│   │   ├── drift.py            #     intended (Git) vs running config, without frr-reload noise
│   │   ├── automation.py       #     Nornir tasks: render + frr-reload (test or apply)
│   │   └── targets.py          #     inventory → Prometheus file_sd targets
│   ├── experiments/            #   break the fabric on purpose and measure the response
│   │   ├── faults.py           #     inject / clear the BGP fault variants
│   │   └── timeline.py         #     MTTD / MTTR per run from var/events.jsonl
│   ├── telemetry/              #   read-only access to the observability stack
│   │   ├── clients.py          #     Prometheus, Loki and Alertmanager queries
│   │   └── watch.py            #     logs alerts as they fire and resolve
│   └── incident/
│       └── verify.py           #     BGP + alerts + drift + reachability check
├── tests/                      # pytest suite (`make unit`)
├── var/                        # runtime state: events.jsonl (git-ignored)
├── Makefile                    # all common commands
└── pyproject.toml, uv.lock, .python-version   # Python 3.12 project managed by uv
```

---

## Prerequisites

| Tool                                         | Why                                   |
|----------------------------------------------|---------------------------------------|
| Linux host (or WSL2 / Linux VM)              | containerlab runs on Linux            |
| [Docker](https://docs.docker.com/engine/install/) | runs the containers              |
| [containerlab](https://containerlab.dev/install/) | deploys the topology             |
| [uv](https://docs.astral.sh/uv/)             | Python env + deps for the automation  |
| `make`, `bash`                               | Makefile and test script              |

Notes:
- containerlab needs root. Either run it with `sudo` (`make deploy CLAB="sudo clab"`) or add your user to the `clab_admins` group.
- Your user must be able to run `docker exec` (be in the `docker` group). `make bgp`, `make test` and every `netops` command that touches a router depend on it.
- `make deploy` / `make redeploy` first build the router image `netops-frr:10.7.1` (`make image`), which bakes in tcpdump, iptables and ip6tables. The build needs internet once; deploys don't. (Installing them with `apk add` at deploy time used to hang on hosts without IPv6 internet: musl prefers the containers' IPv6 default route, the packets are dropped, and `apk` waits forever.)
- The first `make deploy` downloads the exporter binaries from GitHub with `curl`.
- The observability stack uses [Docker Compose v2](https://docs.docker.com/compose/) (`docker compose`) and publishes ports 3000, 3100, 9090, 9093 and 12345 on the host, so those must be free.
- Alertmanager sends notifications to Slack. Put an [incoming webhook](https://api.slack.com/messaging/webhooks) URL in `observability/alertmanager/secrets/slack_webhook` (git-ignored). Without it, alerts still show up in Alertmanager and Grafana, but no messages are sent.

---

## Quick start

```bash
# 1. Clone and enter the repo
git clone https://github.com/AzizK97/netops_agent.git netops_agent && cd netops_agent

# 2. Install the Python package and its dependencies (creates .venv/)
uv sync

# 3. Deploy the lab (6 routers + 6 hosts)
#    also downloads the exporters into lab/bin/ and creates lab/logs/<node>/
make deploy            # or: make deploy CLAB="sudo clab"

# 4. Wait ~10–20 s for BGP to converge, then check it
make bgp               # every neighbor should show a prefix count, not "Active"/"Idle"

# 5. Run the reachability test
make test
```

A healthy fabric prints an all-`ok` matrix:

```
       host1  host2  host3  host4  host5  host6
host1  -      ok     ok     ok     ok     ok
host2  ok     -      ok     ok     ok     ok
...
```

The script exits non-zero if any pair fails.

```bash
# 6. Start the observability stack (the lab must be deployed first, see below)
make obs-up

# 7. Open Grafana → Dashboards → NetOps Lab → Fabric Overview
xdg-open http://localhost:3000/d/fabric-overview/fabric-overview

# 8. One-command health check of the whole fabric
make verify
```

`make all` does steps 3, 5 and 6 in one go (redeploy + test + obs-up).

---

## The `netops` CLI

`uv sync` installs the package with a `netops` command. The Make targets call it through `uv run netops`, and you can run it directly too.

| Command | What it does |
|---------|--------------|
| `netops render` | `lab/inventory` + `lab/templates` → `lab/configs/<node>.conf` |
| `netops push [--node X]` | Diff the rendered configs against the running routers (`frr-reload.py --test`). Changes nothing |
| `netops push --apply [--node X]` | Apply the rendered configs live (`frr-reload.py --reload`) |
| `netops targets` | Write the Prometheus scrape targets from the inventory |
| `netops watch` | Poll Alertmanager every second and log alerts as they fire and resolve |
| `netops verify --nodes leaf2,spine1` | Check that the given routers are healthy (see [Alerts and health checks](#alerts-and-health-checks)) |
| `netops fault inject --variant A1 --node leaf2 [--peer eth1] [--mode manual]` | Inject a BGP fault (see [Fault injection and experiments](#fault-injection-and-experiments)) |
| `netops fault inject --blind [--variant B] [--mode manual]` | Inject a random fault without printing where |
| `netops fault clear` | Clear every open fault. `--variant/--node/--peer` clears a specific one |
| `netops mark diagnosed [--note "..."]` | Append a manual event to the timeline |
| `netops timeline` | MTTD / TTDiag / MTTR per run, with medians |

Every path and URL comes from `src/netops_agent/config.py`. The observability URLs can be overridden with the `PROM_URL`, `LOKI_URL` and `AM_URL` environment variables (defaults: `localhost:9090`, `:3100`, `:9093`).

Run the unit tests with `make unit`.

---

## Config automation workflow

The files in `lab/configs/` are **generated** — don't edit them by hand. Change the inventory or template and re-render.

```
lab/inventory/*.yml ──┐
                      ├──► netops render ──► lab/configs/<node>.conf ──(bind mount)──► /etc/frr/frr.conf
lab/templates/*.j2 ───┘                                                                     │
                                                       netops push ──► frr-reload.py ───────┘
                                                       (default = diff, --apply = reload)
```

| Step | Command        | What it does                                                                                  |
|------|----------------|-----------------------------------------------------------------------------------------------|
| 1    | `make render`  | Renders `frr.conf.j2` for every inventory host into `lab/configs/<host>.conf` (and regenerates the Prometheus targets). |
| 2    | `make diff`    | Renders, then runs `frr-reload.py --test` in each container: shows the lines that would be added/removed vs. the running config. Changes nothing. |
| 3    | `make push`    | Renders, then runs `frr-reload.py --reload`: applies the changes live, no container restart. |

Because `lab/configs/` is bind-mounted into the containers, the rendered file is already visible at `/etc/frr/frr.conf` inside each router. `push` only has to tell FRR to reload it.

Limit to one router:

```bash
make diff NODE=leaf1      # diff leaf1 only
make push NODE=leaf1      # apply on leaf1 only
```

### Example: adding a leaf

1. Add the node, its links and its hosts in `lab/topology.clab.yml` (bind `configs/leaf5.conf` like the other leaves).
2. Add `leaf5` to `lab/inventory/hosts.yml` (asn, loopback, fabric_ports, gateway) and add the new port to each spine's `fabric_ports`.
3. `make render` → `make redeploy` (new nodes need a redeploy; changes to existing nodes only need `make push`).
4. Add `leaf5` to `LEAVES` in the `Makefile`, add the new hosts to `lab/reachability.sh` and run `make test`.

---

## Observability

### How it fits together

```
 each router (spine1..leaf4)                       observability/compose.yml  (project "obs")
┌──────────────────────────────┐
│ frr_exporter  :9342  BGP, RIB │◄──── scrape every 5s ──── Prometheus :9090 ──► Alertmanager :9093 ──► Slack
│ node_exporter :9100  ifaces   │                               │                      │
│ /var/log/frr/frr.log ─────────┼─► lab/logs/<node>/frr.log ◄── Alloy :12345 ──► Loki :3100
└──────────────────────────────┘     (bind mount)                │                 │     │
                                                                  └──── Grafana :3000 ┘     │
                                                     netops watch / verify ◄────────────────┘
```

- **Metrics.** `make deploy` downloads `frr_exporter` and `node_exporter` into `lab/bin/`. `lab/topology.clab.yml` bind-mounts them into every router and starts them with `exec`. `frr_exporter` runs with the OSPF and BFD collectors disabled, since neither daemon is enabled. `node_exporter` only runs the `netdev` and `netclass` collectors.
- **Scrape targets come from the inventory.** `netops targets` (`make targets`) reads `lab/inventory/` with Nornir and writes `observability/prometheus/targets/{frr,node}.yml`. Every target carries `node`, `role` and `asn` labels. Prometheus reads these files through `file_sd_configs`, so adding a router to the inventory and running `make targets` is enough; no Prometheus restart is needed. `make render` and `make obs-up` both run `make targets` first.
- **Logs.** The template sets `log file /var/log/frr/frr.log informational` with millisecond timestamps. Each router's `/var/log/frr` is bind-mounted to `lab/logs/<node>/`, and Alloy tails `*/frr.log` and pushes the lines to Loki with `job="frr"` and a `node` label taken from the path.
- **Networking.** The compose services join the existing `clab` Docker network that containerlab creates, which is why the lab has to be deployed before `make obs-up`. On that network Prometheus reaches the routers by container name (`clab-data_center-leaf1:9342`).
- **Grafana** is provisioned from files: the Prometheus (`uid: prom`), Loki (`uid: loki`) and Alertmanager (`uid: am`) datasources and a dashboard provider that loads every `.json` in `observability/grafana/dashboards/` into the **NetOps Lab** folder. Anonymous access is enabled with the Admin role, so there is no login (lab only).

### Running it

```bash
make deploy      # lab first: creates the clab network, lab/logs/ and lab/bin/
make obs-up      # renders the targets, then docker compose up -d --force-recreate
make obs-down    # stop the stack; metrics, logs and Grafana state stay in Docker volumes
```

`make obs-up` always recreates the containers. Stored data lives in named volumes and is kept. See [Known quirks](#known-quirks) for why. To wipe the stored data too: `docker compose -f observability/compose.yml down -v`.

| UI           | URL                                               | Use it for                                    |
|--------------|---------------------------------------------------|-----------------------------------------------|
| Grafana      | http://localhost:3000/d/fabric-overview/fabric-overview | Fabric Overview dashboard, Explore (PromQL / LogQL) |
| Prometheus   | http://localhost:9090/targets                     | All 12 targets (6 × `frr`, 6 × `node`) should be **UP** |
| Prometheus   | http://localhost:9090/alerts                      | Alert rules and their state                   |
| Alertmanager | http://localhost:9093                             | Active alerts                                 |
| Alloy        | http://localhost:12345                            | Log pipeline graph and component health       |
| Loki         | http://localhost:3100/ready                       | API only; browse logs from Grafana            |

Prometheus is started with `--web.enable-lifecycle`, so after editing `prometheus.yml` or a rule file you can reload it without a restart:

```bash
curl -X POST localhost:9090/-/reload
```

### The Fabric Overview dashboard

The panels are grouped into rows that each answer one question. Crosshairs are shared across panels, the default range is the last hour with a 10 s refresh, and a **Node** filter at the top applies to every panel.

| Row | Panels |
|-----|--------|
| **Health** | Tiles that are green at 0 (or 100 %) and turn red/orange otherwise: % of BGP sessions established, sessions not established, session resets in the time range, fabric ports down, scrape targets down, `ADJCHANGE` log events in the time range |
| **BGP control plane** | Session state over time (one row per session, red when down), prefixes received per session, IPv4 routes in the RIB per node |
| **Fabric links** | Throughput of the 8 leaf–spine links measured on the leaf side (leaf → spine above zero, spine → leaf below), fabric port state over time, drops + errors per interface |
| **Logs** | FRR log volume per node and the raw FRR logs |

A failure shows up in every row at the same time, so you can read it top to bottom. To try it, take a link down and watch the dashboard:

```bash
docker exec clab-data_center-leaf1 ip link set eth1 down    # break leaf1 ↔ spine1
docker exec clab-data_center-leaf1 ip link set eth1 up      # restore it
```

If you zoom into a graph, the dashboard switches to a fixed time range and stops following live data. Pick **Last 1 hour** in the time picker (or press `Ctrl+Z`) to go back.

### Editing the dashboard

`observability/grafana/dashboards/fabric.json` is the source of truth; Grafana re-reads the folder about every 10 s.

1. Edit the dashboard in the Grafana UI.
2. **Export → Export as JSON** and **overwrite** `fabric.json`. Keep `metadata.name` as `fabric-overview`.
3. Don't save extra exports into `dashboards/`, and don't import the file through **Dashboards → Import**. Two files with the same `metadata.name` make Grafana stop updating the whole folder (`the same UID is used more than once` in `docker logs obs-grafana-1`). If that happens, remove the duplicates and run `docker restart obs-grafana-1`.

---

## Alerts and health checks

### Alert rules

`observability/prometheus/rules/fabric.yml` defines three groups:

| Group | Alerts |
|-------|--------|
| `fabric.bgp` | `BGPSessionDown` (state not Established for 15 s), `BGPSessionMissing` (a session reported during the last hour no longer exists), `BGPSessionFlapping` (≥ 3 resets in 10 min), `BGPNoPrefixesReceived` (Established but 0 prefixes for 1 min) |
| `fabric.interfaces` | `FabricLinkDown`, `HostPortDown`, `InterfaceErrors`, `InterfaceDrops` |
| `fabric.monitoring` | `ExporterDown`, `FRRCollectorFailing` |

`BGPSessionMissing` exists because removing a neighbor makes its metric series **disappear** on that router instead of dropping to 0, so a `== 0` rule alone would never fire on that side.

Alertmanager (`observability/alertmanager/alertmanager.yml`) groups alerts by `alertname` and `node`, with no initial wait, and sends them to Slack. Two inhibit rules cut duplicate noise:
- a `FabricLinkDown` mutes the `BGPSessionDown` on the same node and interface (the link is the cause);
- an `ExporterDown` or `FRRCollectorFailing` mutes `BGPSessionMissing` on that node (the metrics are gone because monitoring is blind, not because the session is).

### `make watch`: the alert timeline

```bash
make watch
```

Polls Alertmanager every second and prints each alert when it fires and when it resolves:

```
[watch] polling Alertmanager, Ctrl-C to stop
[watch] FIRED    BGPSessionDown spine1 eth2
[watch] resolved BGPSessionDown spine1 eth2
```

Each transition is also appended to `var/events.jsonl` as an `alert_fired` / `alert_resolved` record with a timestamp, the alert name, node, peer and fingerprint. Alerts are tracked by their Alertmanager fingerprint, so the same alert is logged once while it stays active. Start the watcher while the fabric is healthy: any alert that's already active when it starts is logged as newly fired.

It polls Alertmanager's API instead of receiving its notifications on purpose. Notifications are delayed by Alertmanager's grouping timers, and resolved notifications can arrive minutes late, while the API shows the current state immediately.

### `make verify`: is it actually fixed?

```bash
make verify                       # all six routers
make verify NODES=leaf2,spine1    # a subset (comma- or space-separated)
```

Runs four checks on the given routers:

| Check | Passes when |
|-------|-------------|
| `bgp` | Each router has as many Established sessions as it has `fabric_ports` in the inventory. Counting catches sessions whose series has disappeared, not only those at 0 |
| `alerts` | No active alert carries a `node` label from the list |
| `drift` | The running config matches the rendered one, ignoring the known frr-reload noise |
| `reachability` | `lab/reachability.sh` exits 0 (only run once the other three pass, since it's the slow one) |

It re-checks every 5 s for up to 90 s, because BGP, Prometheus and Alertmanager each need a few seconds to catch up after a change. The result goes to the terminal and to `var/events.jsonl` (`verified` or `verify_failed`):

```
PASSED after 1.4 s
  bgp           ok
  alerts        ok
  drift         ok
  reachability  ok
```

Always include **both ends** of a link in `NODES`: a session problem caused on a leaf usually raises its alert on the spine.

---

## Fault injection and experiments

The `experiments` package breaks a leaf–spine BGP session in a controlled way, so the alerting, the troubleshooting workflow and the fix can be exercised and timed on demand.

### The fault variants

A fault always targets a **leaf** and one of its **fabric ports** (`eth1` = session to spine1, `eth2` = session to spine2). Host ports are never touched.

| Variant | What it changes on the leaf | What BGP does | Alerts | `make diff` | How it's cleared |
|---------|-----------------------------|---------------|--------|-------------|------------------|
| **A1** neighbor removed | `no neighbor ethX` under `router bgp` | The leaf tears the session down (*Cease / Peer De-configured*). The spine keeps retrying and stays `Active` | `BGPSessionDown` on the spine, `BGPSessionMissing` on the leaf (its series disappears) | Shows the missing `neighbor` line | Restore the intended config (`frr-reload` from `lab/configs/`) |
| **A2** wrong remote-as | `neighbor ethX interface remote-as 65099` | The spine's OPEN says AS 65000, so the leaf rejects it (*OPEN Message Error / Bad Peer AS*) and never reaches Established | `BGPSessionDown` on both ends | Shows the `remote-as` change | Restore the intended config |
| **B** TCP/179 blocked | Two `ip6tables` DROP rules on `INPUT` for TCP port 179 on that interface | Nothing happens until the 9 s hold time expires (*Hold Timer Expired*), then reconnects fail | `BGPSessionDown` on both ends, a few seconds later than A1/A2 | **Clean**: the config is correct | Delete the two `ip6tables` rules |

Variant B uses `ip6tables` because the sessions are BGP unnumbered over IPv6 link-local addresses. Its diff is clean on purpose: restoring the config would change nothing, so the fault can only be found by looking past the config.

**Impact:** a single fault never cuts host traffic. The leaf still has its session to the other spine, BGP withdraws only the routes learned over the broken session, and ECMP sends everything through the remaining spine. Ping and `make test` stay green. The impact is lost redundancy and half the fabric capacity, which shows in `make routes NODE=<leaf>` (one next hop instead of two), in `traceroute`, and in the dashboard's link traffic.

### Injecting and clearing

```bash
make fault-bgp VARIANT=A1 NODE=leaf2 PEER=eth1   # NODE is required; VARIANT defaults to A1, PEER to eth1
make fault-blind                                 # random variant, leaf and port; the target is not printed
make fault-blind VARIANT=B                       # random leaf and port, fixed variant
make fault-clear                                 # clear every open fault
```

Safety rails in `faults.py`:
- Only one fault can be open at a time. A new inject is refused until the previous one is cleared, so every run on the timeline has a single cause.
- An inject is refused if the target leaf already differs from its rendered config.
- The variant, the node (leaves only) and the port (fabric ports only) are validated against the inventory before anything changes.
- `fault_injected` is logged **before** the change is made, so its timestamp (T0) is never later than the fault.

Open faults are worked out from `var/events.jsonl`: an inject on a `(node, port)` stays open until a `fault_cleared` for the same pair.

### The event timeline

Everything is appended to one file, `var/events.jsonl`, one JSON record per line with a Unix timestamp:

| Event | Written by |
|-------|-----------|
| `fault_injected` / `fault_cleared` | `make fault-bgp`, `make fault-blind`, `make fault-clear` |
| `alert_fired` / `alert_resolved` | `make watch` |
| `diagnosed` (or any name) | `make mark EVENT=diagnosed NOTE="..."` |
| `verified` / `verify_failed` | `make verify` |

`make timeline` splits the file into **runs** (each `fault_injected` starts one) and measures everything from that run's T0:

| Metric | Definition |
|--------|------------|
| **MTTD** | first `alert_fired` − T0 (the alert is visible in Alertmanager) |
| **TTDiag** | first `diagnosed` − T0 |
| **MTTR** | first `verified` − T0 |

It prints one row per run and the median (min–max) per variant and mode:

```
variant mode    target         MTTD  TTDiag   MTTR
A1      manual  leaf2/eth1     19.6   ...      ...

median (range)
A1   manual  MTTD 19.6 (17.9–21.8) n=3   TTDiag ...   MTTR ...
```

`MODE` (`manual` by default) tags each run so different ways of handling the same fault can be compared side by side, e.g. `make fault-blind VARIANT=A1 MODE=script`.

### Running a measured experiment

1. Terminal 1: `make watch`, with the fabric healthy (`make verify` passes).
2. Terminal 2: `make fault-blind VARIANT=A1` (or `B`).
3. Find the cause with Grafana, Alertmanager, `make bgp`, `make vtysh` and `make diff`.
4. When the root cause is known: `make mark EVENT=diagnosed NOTE="A1 on leaf2 eth1"`.
5. Fix it: `make fault-clear`.
6. `make verify NODES=<leaf>,<spine>` logs `verified` once everything is healthy again.
7. Wait until `make watch` shows every alert resolved before the next run.
8. `make timeline` for the numbers.

Don't break the same session three times within 10 minutes: `BGPSessionFlapping` fires, as it should. To start a fresh series of measurements, move the old log aside (`mv var/events.jsonl var/events.old.jsonl`).

---

## Make targets

Run `make` or `make help` for the list.

| Target                       | Description                                         |
|------------------------------|-----------------------------------------------------|
| `make deploy`                | Deploy the lab                                      |
| `make destroy`               | Destroy the lab                                     |
| `make redeploy`              | Deploy with `--reconfigure` (fresh start)           |
| `make test`                  | Run the host reachability matrix                    |
| `make all`                   | `redeploy` + `test` + `obs-up`                      |
| `make inspect`               | List nodes and their management IPs                 |
| `make graph`                 | Serve the topology graph in a browser               |
| `make bgp`                   | `show bgp summary` on all spines and leaves         |
| `make routes NODE=leaf2`     | `show ip route` on a node (default `leaf1`)         |
| `make vtysh NODE=spine1`     | Interactive FRR shell on a node                     |
| `make shell NODE=host3`      | `sh` on any node, hosts included                    |
| `make logs NODE=leaf1`       | Container logs                                      |
| `make edgeshark-up` / `-down`| Install/remove Edgeshark for packet capture         |
| `make clean`                 | Destroy + remove lab artifacts (`--cleanup`)        |
| `make render`                | Generate `lab/configs/` from inventory + template   |
| `make diff [NODE=x]`         | Render + show the diff against running routers      |
| `make push [NODE=x]`         | Render + apply the configs live                     |
| `make exporters`             | Download `frr_exporter` and `node_exporter` into `lab/bin/` (run by `deploy`) |
| `make logdirs`               | Create `lab/logs/<node>/` for the FRR log files (run by `deploy`) |
| `make targets`               | Generate the Prometheus targets from the inventory  |
| `make obs-up`                | `targets` + (re)create the observability stack      |
| `make obs-down`              | Stop the observability stack                        |
| `make watch`                 | Print and log alerts as they fire and resolve       |
| `make verify [NODES=a,b]`    | BGP + alerts + drift + reachability check (default: all routers) |
| `make fault-bgp VARIANT=A1\|A2\|B NODE=leafX [PEER=eth1] [MODE=manual]` | Inject a BGP fault on a leaf fabric port (`NODE` required) |
| `make fault-blind [VARIANT=x] [MODE=manual]` | Inject a random fault, target hidden |
| `make fault-clear`           | Clear every open fault                              |
| `make mark EVENT=diagnosed [NOTE="..."]` | Log a manual event on the timeline      |
| `make timeline`              | MTTD / TTDiag / MTTR per run and per variant + mode |
| `make unit`                  | Run the pytest suite                                |

---

## Verifying the fabric

```bash
make verify                               # the one-command check
make bgp                                  # all sessions Established
make routes NODE=leaf1                    # 192.168.2/3/4.0/24 with two next hops (ECMP)
docker exec clab-data_center-host1 traceroute 192.168.4.10   # host1 → leaf1 → spine → leaf4 → host6
```

To capture traffic on a router: `docker exec -it clab-data_center-spine1 tcpdump -ni eth1`, or use Edgeshark (`make edgeshark-up`).

---

## Known quirks

- **`make diff` is never fully empty.** Even right after a push, `frr-reload.py --test` reports `no use-underlays-nexthop-weight` to delete under `router bgp` and `service integrated-vtysh-config` to add, on every router. This comes from implicit defaults that the reload script's diff doesn't account for. It's harmless; real changes show up alongside it. `fabric/drift.py` ignores exactly these two lines, so `make verify` reports a healthy router as drift-free.
- **The observability containers are recreated on every `make obs-up`.** They join the external `clab` network, and Docker stores a network by its ID. When containerlab deletes and recreates that network (for example on a destroy/deploy while the stack is stopped), stopped containers still point to the old ID and fail to start with `network … not found`. `--force-recreate` attaches them to the current network.
- **Config files are mounted read-only.** Edit inputs on the host and re-render; changes made inside a container with `write memory` won't survive.
- **Host IPs and bridges** (`br0` on leaf1/leaf3) are set up by `exec` commands in `lab/topology.clab.yml`, not by the automation. They are lost if a container restarts outside of containerlab.
- **The exporters are started with `nohup` from `exec`.** If a router container restarts outside of containerlab they don't come back; run `make redeploy`.
- **`lab/logs/` is world-writable** (`chmod 777`) because FRR writes as uid 100 inside the container, and the log files are mode 600. Alloy can read them because it runs as root in its container (lab only).
- **Log timestamps in Loki are the time Alloy read the line**, not the timestamp FRR wrote (FRR writes UTC). They are usually within a second of each other.
- **`vtysh` prints `Can't open configuration file /etc/frr/vtysh.conf`** on every command. The lab uses one integrated `frr.conf`, so the message is harmless.

---

## Teardown

```bash
make obs-down   # stop the observability stack first (it is attached to the clab network)
make destroy    # stop and remove the containers
make clean      # same, plus delete the lab/clab-data_center/ directory
```
