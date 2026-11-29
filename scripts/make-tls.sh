#!/usr/bin/env bash
# Makes a private certificate authority and one certificate for Keycloak, signed by it.
# For a kind cluster only: the certificate is for https://localhost:8443 and for Keycloak's names inside the cluster.
# The authority's private key is deleted as soon as the certificate is signed, so nothing else can be signed with it.
#
#   scripts/make-tls.sh <folder>     writes ca.crt, tls.crt and tls.key there
set -euo pipefail

out="$1"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
  -subj "/CN=Aegis local certificate authority" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign" \
  -keyout "$work/ca.key" -out "$out/ca.crt" 2>/dev/null

openssl req -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -subj "/CN=keycloak" -keyout "$out/tls.key" -out "$work/tls.csr" 2>/dev/null

cat >"$work/extensions" <<'EXTENSIONS'
subjectAltName=DNS:localhost,IP:127.0.0.1,DNS:keycloak,DNS:keycloak.identity,DNS:keycloak.identity.svc,DNS:keycloak.identity.svc.cluster.local
extendedKeyUsage=serverAuth
keyUsage=critical,digitalSignature
EXTENSIONS

# 397 days is the longest a browser accepts. To renew: delete the Secret keycloak-tls and run `make cluster-up` again.
openssl x509 -req -in "$work/tls.csr" -CA "$out/ca.crt" -CAkey "$work/ca.key" \
  -CAserial "$work/ca.srl" -CAcreateserial -days 397 -extfile "$work/extensions" -out "$out/tls.crt" 2>/dev/null
