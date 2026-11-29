#!/usr/bin/env bash
# Creates what the cluster needs and Git must never hold:
#   for Keycloak    the admin password, the database password and the certificate
#   for the console the key that seals its session cookie
#   for the agents  the flight recorder's database password, and the key pair behind every approval
# The agent service's own sign-in is not made here: Keycloak makes it, and identity/agent_client.py fetches it.
# Each one is made once, from new random values, and is left alone when it already exists.
set -euo pipefail

for namespace in identity console agents; do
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

have agents clio-db || password 24 | kubectl -n agents create secret generic clio-db \
  --from-file=password=/dev/stdin

# The approval key pair. The private half signs an admin's go and belongs to the agent service alone.
# openssl writes it to a pipe, so it never touches a disk here.
have agents approval-private || openssl genpkey -algorithm ed25519 | kubectl -n agents create secret generic approval-private \
  --from-file=private.pem=/dev/stdin
# The public half only checks a signature, so it is a ConfigMap. The tool that makes changes gets this half and no other.
kubectl -n agents get secret approval-private -o 'jsonpath={.data.private\.pem}' | base64 -d | openssl pkey -pubout |
  kubectl -n agents create configmap approval-public --from-file=public.pem=/dev/stdin --dry-run=client -o yaml |
  kubectl apply -f -

# The console and the agent services have to trust Keycloak's certificate. The authority's certificate is public,
# so it is a ConfigMap. It is written again on every run, so that it follows a renewed certificate.
for namespace in console agents; do
  kubectl -n identity get secret keycloak-tls -o 'jsonpath={.data.ca\.crt}' | base64 -d |
    kubectl -n "$namespace" create configmap keycloak-ca --from-file=ca.crt=/dev/stdin --dry-run=client -o yaml |
    kubectl apply -f -
done
