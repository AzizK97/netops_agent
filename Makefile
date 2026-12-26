CLAB   ?= clab
LAB    := data_center
LABDIR := lab
TOPO   := $(LABDIR)/topology.clab.yml
BIN    := $(LABDIR)/bin
LOGS   := $(LABDIR)/logs
PREFIX := clab-$(LAB)
NODE   ?= leaf1
OBS_COMPOSE := observability/compose.yml
FRR_IMAGE   := netops-frr:10.7.1

comma := ,
empty :=
space := $(empty) $(empty)

NETOPS  := uv run netops
VARIANT ?= A1
PEER    ?= eth1
MODE    ?= manual
RUNS    ?= 5

SPINES := spine1 spine2
LEAVES := leaf1 leaf2 leaf3 leaf4
NODES  ?= $(SPINES) $(LEAVES)

FRR_EXP_VER  := 1.12.0
NODE_EXP_VER := 1.12.1

.DEFAULT_GOAL := help
.PHONY: help image deploy destroy redeploy test all inspect graph bgp routes vtysh shell logs edgeshark-up edgeshark-down clean render diff push exporters targets obs-up obs-down logdirs fault-bgp fault-blind fault-clear mark unit watch verify timeline runbook agent approve reject bench eval

help:
	@echo "make image          build the FRR router image (tcpdump, iptables baked in)"
	@echo "make deploy         deploy the lab"
	@echo "make destroy        destroy the lab"
	@echo "make redeploy       deploy --reconfigure"
	@echo "make test           run lab/reachability.sh"
	@echo "make all            redeploy + test"
	@echo "make inspect        show nodes and IPs"
	@echo "make graph          open the topology graph"
	@echo "make bgp            BGP summary on all spines and leaves"
	@echo "make routes NODE=x  show ip route on a node (default leaf1)"
	@echo "make vtysh NODE=x   open vtysh on a node"
	@echo "make shell NODE=x   open a shell on a node (hosts too)"
	@echo "make logs NODE=x    container logs of a node"
	@echo "make edgeshark-up / edgeshark-down"
	@echo "make clean          destroy + remove lab artifacts"
	@echo "make render         render configs/ from inventory + templates"
	@echo "make diff           render + show diff against running config"
	@echo "make push           render + apply to the routers"
	@echo "make exporters      download exporter binaries into lab/bin/"
	@echo "make targets        generate the targets for Prometheus"
	@echo "make obs-up         bring the observability up"
	@echo "make obs-down       bring the observability  down"
	@echo "make logdirs        creates the log directories for the FRR routers"
	@echo "make fault-bgp VARIANT=A1|A2|B NODE=leafX PEER=eth1  inject a BGP fault"
	@echo "make fault-blind    random fault, target hidden"
	@echo "make fault-clear    clear the last open fault"
	@echo "make mark EVENT=diagnosed [NOTE=...]  log a manual timeline event"
	@echo "make unit           run the pytest suite"
	@echo "make watch          log alert_fired / alert_resolved from Alertmanager"
	@echo "make verify NODES=leaf2,spine1  check BGP, alerts, drift, reachability"
	@echo "make timeline       MTTD / MTTR per run"

image:
	docker build --network host -t $(FRR_IMAGE) - < $(LABDIR)/Dockerfile.frr

deploy: image exporters logdirs
	$(CLAB) deploy -t $(TOPO)

destroy: obs-down
	$(CLAB) destroy -t $(TOPO)

redeploy: image exporters logdirs
	$(CLAB) deploy -t $(TOPO) --reconfigure

test:
	./$(LABDIR)/reachability.sh

all: redeploy test obs-up

inspect:
	$(CLAB) inspect -t $(TOPO)

graph:
	$(CLAB) graph -t $(TOPO)

bgp:
	@for n in $(SPINES) $(LEAVES); do \
		echo "=== $$n ==="; \
		docker exec $(PREFIX)-$$n vtysh -c 'show bgp summary'; \
	done

routes:
	docker exec $(PREFIX)-$(NODE) vtysh -c 'show ip route'

vtysh:
	docker exec -it $(PREFIX)-$(NODE) vtysh

shell:
	docker exec -it $(PREFIX)-$(NODE) sh

logs:
	docker logs $(PREFIX)-$(NODE)

edgeshark-up:
	sudo $(CLAB) tools edgeshark install

edgeshark-down:
	sudo $(CLAB) tools edgeshark uninstall

clean:
	$(CLAB) destroy -t $(TOPO) --cleanup

render: targets
	$(NETOPS) render

diff: render
	$(NETOPS) push $(if $(filter command line,$(origin NODE)),--node $(NODE))

push: render
	$(NETOPS) push --apply $(if $(filter command line,$(origin NODE)),--node $(NODE))

targets:
	$(NETOPS) targets

exporters: $(BIN)/frr_exporter $(BIN)/node_exporter

$(BIN)/frr_exporter:
	mkdir -p $(BIN)
	curl -sL https://github.com/tynany/frr_exporter/releases/download/v$(FRR_EXP_VER)/frr_exporter-$(FRR_EXP_VER).linux-amd64.tar.gz \
	  | tar xz -C $(BIN) --strip-components=1 frr_exporter-$(FRR_EXP_VER).linux-amd64/frr_exporter

$(BIN)/node_exporter:
	mkdir -p $(BIN)
	curl -sL https://github.com/prometheus/node_exporter/releases/download/v$(NODE_EXP_VER)/node_exporter-$(NODE_EXP_VER).linux-amd64.tar.gz \
	  | tar xz -C $(BIN) --strip-components=1 node_exporter-$(NODE_EXP_VER).linux-amd64/node_exporter

obs-up: targets
	docker compose -f $(OBS_COMPOSE) up -d --force-recreate

obs-down:
	docker compose -f $(OBS_COMPOSE) down

logdirs:
	mkdir -p $(addprefix $(LOGS)/,$(SPINES) $(LEAVES))
	chmod 777 $(LOGS)/*

fault-bgp:
	$(if $(filter command line,$(origin NODE)),,$(error NODE=leafX is required, e.g. make fault-bgp VARIANT=A1 NODE=leaf2))
	$(NETOPS) fault inject --variant $(VARIANT) --node $(NODE) --peer $(PEER) --mode $(MODE)

fault-blind:
	$(NETOPS) fault inject --blind $(if $(filter command line, $(origin VARIANT)), --variant $(VARIANT)) --mode $(MODE)

fault-clear:
	$(NETOPS) fault clear

mark:
	$(NETOPS) mark $(EVENT) $(if $(NOTE),--note "$(NOTE)")

unit:
	uv run pytest -q

watch:
	$(NETOPS) watch

verify:
	$(NETOPS) verify --nodes $(subst $(space),$(comma),$(strip $(NODES)))

timeline:
	$(NETOPS) timeline

runbook:        ## deterministic script mode on the firing alerts
	$(NETOPS) runbook

agent:          ## LangGraph agent on the firing alerts (stops at the approval box)
	$(NETOPS) agent run

approve:        ## make approve INC=inc-...
	$(NETOPS) agent approve $(INC)

reject:         ## make reject INC=inc-... REASON=...
	$(NETOPS) agent reject $(INC) --reason "$(REASON)"

bench:          ## make bench MODEL=qwen3:4b URL=http://localhost:8080/v1
	$(NETOPS) bench $(if $(MODEL),--model $(MODEL)) $(if $(URL),--url $(URL)) -k 3

eval:           ## make eval VARIANT=A1 MODE=script RUNS=5
	$(NETOPS) eval --variant $(VARIANT) --mode $(MODE) --runs $(RUNS)
