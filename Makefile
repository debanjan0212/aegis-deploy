# Keycloak, and the script that adds users to it. See README.md.
#
# On this machine, with Docker:
#   make up              start Keycloak and the mail catcher
#   make users-dry-run   show what `make users` would do
#   make users           create the users listed in identity/users.csv
#   make down            stop, and keep the data
#   make reset           stop, and delete every user and setting
#
# On the cluster kubectl points at, through Argo CD:
#   make cluster-up      install Keycloak, its database, its certificate, and the console
#   make cluster-users   create the users listed in identity/users.csv
#   make cluster-open    reach the console, Keycloak and the mail catcher from your browser
#   make cluster-status  what Argo CD and the pods are doing
#   make cluster-down    remove it, and delete every user and setting
COMPOSE := docker compose --project-directory identity
ENV     := identity/.env
USERS   ?= identity/users.csv
WITH_ENV := set -a && . ./$(ENV) && set +a &&
# The commit Argo CD installs. CI sets it to the commit under test.
REVISION ?= main

.PHONY: up down reset logs users users-dry-run install lint test e2e check \
	cluster-up cluster-agent-client cluster-ask cluster-users cluster-open cluster-status cluster-e2e cluster-down

# The admin password is made here, once, and kept in a file Git ignores.
$(ENV):
	@umask 077 && printf 'KEYCLOAK_ADMIN_USER=admin\nKEYCLOAK_ADMIN_PASSWORD=%s\n' "$$(openssl rand -hex 16)" > $@
	@echo "Created $@ with a new admin password."

up: $(ENV)
	$(COMPOSE) up -d
	@printf "Waiting for Keycloak"
	@for try in $$(seq 1 60); do curl -fsS -o /dev/null http://localhost:8080/realms/aegis 2>/dev/null && break; printf "."; sleep 3; done; echo
	@curl -fsS -o /dev/null http://localhost:8080/realms/aegis || { echo "Keycloak did not start. Look at: make logs"; exit 1; }
	@echo "Admin screen:   http://localhost:8080/admin    (user and password are in $(ENV))"
	@echo "Caught emails:  http://localhost:8025"

down:
	$(COMPOSE) stop

reset:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs --tail 100 keycloak

users: $(ENV)
	@$(WITH_ENV) python3 identity/add_users.py $(USERS)

users-dry-run: $(ENV)
	@$(WITH_ENV) python3 identity/add_users.py $(USERS) --dry-run

install:  ## the one tool the checks need, by exact version and checksum
	pip install --require-hashes -r requirements-dev.lock

lint:
	ruff check .
	ruff format --check .
	python3 -m json.tool identity/realm.json >/dev/null
	bash -n scripts/*.sh
	kubectl kustomize clusters/kind/identity >/dev/null
	kubectl kustomize clusters/kind/console >/dev/null
	kubectl kustomize clusters/kind/agents >/dev/null
	@for image in quay.io/keycloak/keycloak docker.io/axllent/mailpit docker.io/library/postgres ghcr.io/debanjan0212/aegis-web \
		ghcr.io/debanjan0212/iris-model-router ghcr.io/debanjan0212/clio-flight-recorder ghcr.io/debanjan0212/aegis-connectors \
		ghcr.io/debanjan0212/aegis-agents; do \
		versions="$$(grep -rhoE "$$image:[v0-9.]+" identity console agents clusters tests | sort -u)"; \
		[ "$$(echo "$$versions" | wc -l)" = 1 ] || { echo "One image is named with different versions:"; echo "$$versions"; exit 1; }; \
	done

test:  ## needs no Keycloak
	python3 -m unittest discover -s tests -p "test_*.py"

e2e: $(ENV)  ## needs `make up` first
	@$(WITH_ENV) python3 tests/e2e.py

check: lint test


# ---- on a cluster. kubectl must point at one that has Argo CD: aegis-infra makes that.

# Wait until Argo CD reports every named application synced and healthy, or give up after ten minutes. Name at least two.
define wait_for
for try in $$(seq 1 120); do \
	state="$$(kubectl -n argocd get application $(1) -o jsonpath='{range .items[*]}{.status.sync.status} {.status.health.status}{"\n"}{end}' 2>/dev/null | sort -u)"; \
	[ "$$state" = "Synced Healthy" ] && break; printf "."; sleep 5; \
done; echo; \
[ "$$state" = "Synced Healthy" ] || { kubectl -n argocd get application $(1); echo "Not everything is synced and healthy. Look at: make cluster-status"; exit 1; }
endef

cluster-up:  ## the Secrets first, then hand the rest to Argo CD and wait for it
	@scripts/cluster-secrets.sh
	@for app in identity console agents; do \
		sed 's|targetRevision: main|targetRevision: $(REVISION)|' argocd/$$app.yaml | kubectl apply -f - || exit 1; \
	done
	@printf "Waiting for Argo CD to install Keycloak and the console. The first start takes a few minutes"
	@$(call wait_for,identity console)
	@$(MAKE) --no-print-directory cluster-agent-client
	@printf "Waiting for the agent services"
	@$(call wait_for,identity console agents)
	@echo "Keycloak, the console and the agent services are running. Reach them with: make cluster-open"

cluster-agent-client:  ## give the agent service its sign-in at Keycloak. Part of cluster-up; safe to run again
	@scripts/with-cluster.sh python3 identity/agent_client.py

Q ?=
cluster-ask:  ## ask the agents a question and print every step:  make cluster-ask Q="What is running in the demo namespace?"
	@scripts/with-cluster.sh python3 scripts/ask.py "$(Q)"

cluster-users:
	@scripts/with-cluster.sh python3 identity/add_users.py $(USERS)

cluster-open:  ## stays open until you press Ctrl-C
	@scripts/with-cluster.sh sh -c 'echo "Console:        http://localhost:3000"; echo "Keycloak:       https://localhost:8443/admin"; echo "Caught emails:  http://localhost:8025"; echo "Press Ctrl-C to close."; while :; do sleep 60; done'

cluster-status:
	-kubectl -n argocd get application identity console agents
	-kubectl -n identity get pods,pvc -o wide
	-kubectl -n console get pods -o wide
	-kubectl -n identity get events --sort-by=.lastTimestamp | tail -25
	-kubectl -n console get events --sort-by=.lastTimestamp | tail -15
	-kubectl -n identity logs deployment/keycloak --all-containers --tail 60
	-kubectl -n console logs deployment/console --all-containers --tail 30
	-kubectl -n agents get pods,pvc -o wide
	-kubectl -n demo get pods -o wide
	-kubectl -n agents get events --sort-by=.lastTimestamp | tail -25
	-for name in agents iris clio tools-read tools-change stand-in-model; do echo "--- $$name"; kubectl -n agents logs deployment/$$name --all-containers --tail 25; done

cluster-e2e:  ## the same checks as `make e2e`, the network policy, a restart of the database and Keycloak, and a check that nothing was lost
	@scripts/with-cluster.sh python3 tests/e2e.py
	@kubectl apply -f tests/intruder.yaml
	@kubectl -n identity wait pod/intruder --for=jsonpath='{.status.phase}'=Failed --timeout=120s >/dev/null; \
	code="$$(kubectl -n identity get pod intruder -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}')"; \
	kubectl -n identity delete pod intruder >/dev/null; \
	[ "$$code" = 2 ] || { echo "FAIL  the pod that is not Keycloak ended with code '$$code'. Only 2, no answer from the database, shows the network policy at work."; exit 1; }
	@echo "ok    a pod that is not Keycloak gets no answer from the database"
	@kubectl apply -f tests/intruder-agents.yaml
	@kubectl -n demo wait pod/intruder --for=jsonpath='{.status.phase}'=Failed --timeout=120s >/dev/null; \
	code="$$(kubectl -n demo get pod intruder -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}')"; \
	kubectl -n demo delete pod intruder >/dev/null; \
	[ "$$code" = 2 ] || { echo "FAIL  the pod that is not the agent service ended with code '$$code'. Only 2, no answer from the change tools, shows the network policy at work."; exit 1; }
	@echo "ok    a pod that is not the agent service gets no answer from the tools that make changes"
	kubectl -n identity rollout restart statefulset/postgres
	kubectl -n identity rollout status statefulset/postgres --timeout=180s
	kubectl -n identity rollout restart deployment/keycloak
	kubectl -n identity rollout status deployment/keycloak --timeout=600s
	@scripts/with-cluster.sh python3 tests/e2e.py --after-restart

cluster-down:
	kubectl -n argocd delete application/identity application/console application/agents \
		appproject/aegis-identity appproject/aegis-console appproject/aegis-agents --ignore-not-found
	kubectl -n argocd delete role/aegis-tools-read rolebinding/aegis-tools-read --ignore-not-found
	kubectl delete namespace identity console agents demo --ignore-not-found
