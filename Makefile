# Keycloak on this machine, and the script that adds users to it. See README.md.
#
#   make up              start Keycloak and the mail catcher
#   make users-dry-run   show what `make users` would do
#   make users           create the users listed in identity/users.csv
#   make down            stop, and keep the data
#   make reset           stop, and delete every user and setting
COMPOSE := docker compose --project-directory identity
ENV     := identity/.env
USERS   ?= identity/users.csv
WITH_ENV := set -a && . ./$(ENV) && set +a &&

.PHONY: up down reset logs users users-dry-run install lint test e2e check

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
	$(COMPOSE) down

reset:
	$(COMPOSE) down --volumes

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

test:  ## needs no Keycloak
	python3 -m unittest discover -s tests -p "test_*.py"

e2e: $(ENV)  ## needs `make up` first
	@$(WITH_ENV) python3 tests/e2e.py

check: lint test
