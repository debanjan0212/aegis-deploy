#!/usr/bin/env bash
# Creates what the cluster needs and Git must never hold:
#   for Keycloak    the admin password, the database password and the certificate
#   for the console the key that seals its session cookie
# Each one is made once, from new random values, and is left alone when it already exists.
set -euo pipefail

for namespace in identity console; do
  kubectl get namespace "$namespace" >/dev/null 2>&1 || kubectl create namespace "$namespace"
done

have() { kubectl -n "$1" get secret "$2" >/dev/null 2>&1; }

# A password goes to kubectl through a pipe, so it never appears in a command line. tr drops the line break openssl adds.
password() { openssl rand -hex "$1" | tr -d '\n'; }

have identity keycloak-admin || password 16 | kubectl -n identity create secret generic keycloak-admin \
  --from-literal=username=admin --from-file=password=/dev/stdin

have identity keycloak-db || password 24 | kubectl -n identity create secret generic keycloak-db \
  --from-file=password=/dev/stdin

if ! have identity keycloak-tls; then
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  "$(dirname "$0")/make-tls.sh" "$work"
  kubectl -n identity create secret generic keycloak-tls --type=kubernetes.io/tls \
    --from-file=tls.crt="$work/tls.crt" --from-file=tls.key="$work/tls.key" --from-file=ca.crt="$work/ca.crt"
fi

have console console-session || password 32 | kubectl -n console create secret generic console-session \
  --from-file=secret=/dev/stdin

# The console has to trust Keycloak's certificate. The authority's certificate is public, so it is a ConfigMap.
# It is written again on every run, so that it follows a renewed certificate.
kubectl -n identity get secret keycloak-tls -o 'jsonpath={.data.ca\.crt}' | base64 -d |
  kubectl -n console create configmap keycloak-ca --from-file=ca.crt=/dev/stdin --dry-run=client -o yaml |
  kubectl apply -f -
