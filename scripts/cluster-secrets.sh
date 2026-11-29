#!/usr/bin/env bash
# Creates what Keycloak needs and Git must never hold: the admin password, the database password and the certificate.
# Each one is made once, from new random values, and is left alone when it already exists.
set -euo pipefail

namespace=identity
kubectl get namespace "$namespace" >/dev/null 2>&1 || kubectl create namespace "$namespace"

have() { kubectl -n "$namespace" get secret "$1" >/dev/null 2>&1; }

# A password goes to kubectl through a pipe, so it never appears in a command line. tr drops the line break openssl adds.
password() { openssl rand -hex "$1" | tr -d '\n'; }

have keycloak-admin || password 16 | kubectl -n "$namespace" create secret generic keycloak-admin \
  --from-literal=username=admin --from-file=password=/dev/stdin

have keycloak-db || password 24 | kubectl -n "$namespace" create secret generic keycloak-db \
  --from-file=password=/dev/stdin

if ! have keycloak-tls; then
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  "$(dirname "$0")/make-tls.sh" "$work"
  kubectl -n "$namespace" create secret generic keycloak-tls --type=kubernetes.io/tls \
    --from-file=tls.crt="$work/tls.crt" --from-file=tls.key="$work/tls.key" --from-file=ca.crt="$work/ca.crt"
fi
