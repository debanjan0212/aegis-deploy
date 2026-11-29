#!/usr/bin/env bash
# Runs one command with the Keycloak on the cluster reachable from this machine:
#
#   https://localhost:8443   Keycloak
#   http://localhost:8025    the mail catcher, when the cluster has one
#
# It opens the port-forwards, tells the command where Keycloak is and how to trust its certificate,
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

secret keycloak-tls 'ca\.crt' >"$work/ca.crt"
export SSL_CERT_FILE="$work/ca.crt"
export KEYCLOAK_URL=https://localhost:8443
export MAILPIT_URL=http://localhost:8025
KEYCLOAK_ADMIN_USER="$(secret keycloak-admin username)"
KEYCLOAK_ADMIN_PASSWORD="$(secret keycloak-admin password)"
export KEYCLOAK_ADMIN_USER KEYCLOAK_ADMIN_PASSWORD

answers() { curl -fsS -o /dev/null --cacert "$work/ca.crt" "$KEYCLOAK_URL/realms/aegis" 2>/dev/null; }
for _ in $(seq 1 30); do
  answers && break
  sleep 1
done
if ! answers; then
  echo "Keycloak did not answer on $KEYCLOAK_URL. Is port 8443 free, and is the pod running? Try: make cluster-status" >&2
  exit 1
fi

"$@"
