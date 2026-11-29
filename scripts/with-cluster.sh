#!/usr/bin/env bash
# Runs one command with what is on the cluster reachable from this machine:
#
#   http://localhost:3000    the console
#   https://localhost:8443   Keycloak
#   http://localhost:8025    the mail catcher, when the cluster has one
#
# It opens the port-forwards, tells the command where things are and how to trust Keycloak's certificate,
# and closes everything when the command ends.
#
#   scripts/with-cluster.sh python3 identity/add_users.py identity/users.csv
set -euo pipefail

namespace=identity
work="$(mktemp -d)"
forwards=()
cleanup() {
  kill "${forwards[@]}" 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

secret() { kubectl -n "$namespace" get secret "$1" -o "jsonpath={.data.$2}" | base64 -d; }

kubectl -n "$namespace" port-forward service/keycloak 8443:8443 >/dev/null 2>"$work/keycloak.log" &
forwards+=($!)
if kubectl -n "$namespace" get service mailpit >/dev/null 2>&1; then
  kubectl -n "$namespace" port-forward service/mailpit 8025:8025 >/dev/null 2>"$work/mailpit.log" &
  forwards+=($!)
fi
if kubectl -n console get service console >/dev/null 2>&1; then
  kubectl -n console port-forward service/console 3000:3000 >/dev/null 2>"$work/console.log" &
  forwards+=($!)
  export CONSOLE_URL=http://localhost:3000
fi
# The agent service and the flight recorder, once their pods are running. Before that there is nothing to forward to.
if kubectl -n agents get deployment agents clio >/dev/null 2>&1 &&
  [ "$(kubectl -n agents get deployment agents clio -o 'jsonpath={.items[*].status.readyReplicas}')" = "1 1" ]; then
  kubectl -n agents port-forward service/agents 8083:8083 >/dev/null 2>"$work/agents.log" &
  forwards+=($!)
  kubectl -n agents port-forward service/clio 8081:8081 >/dev/null 2>"$work/clio.log" &
  forwards+=($!)
  export AGENTS_URL=http://localhost:8083 CLIO_URL=http://localhost:8081
fi

secret keycloak-tls 'ca\.crt' >"$work/ca.crt"
export SSL_CERT_FILE="$work/ca.crt"
export KEYCLOAK_URL=https://localhost:8443
export MAILPIT_URL=http://localhost:8025
KEYCLOAK_ADMIN_USER="$(secret keycloak-admin username)"
KEYCLOAK_ADMIN_PASSWORD="$(secret keycloak-admin password)"
export KEYCLOAK_ADMIN_USER KEYCLOAK_ADMIN_PASSWORD

answers() {
  curl -fsS -o /dev/null --cacert "$work/ca.crt" "$KEYCLOAK_URL/realms/aegis" 2>/dev/null &&
    { [ -z "${CONSOLE_URL:-}" ] || curl -fsS -o /dev/null "$CONSOLE_URL/sign-in" 2>/dev/null; }
}
for _ in $(seq 1 30); do
  answers && break
  sleep 1
done
if ! answers; then
  echo "Keycloak on $KEYCLOAK_URL or the console on ${CONSOLE_URL:-(not installed)} did not answer." >&2
  echo "Are ports 8443 and 3000 free, and are the pods running? Try: make cluster-status" >&2
  exit 1
fi

"$@"
