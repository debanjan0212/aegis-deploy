#!/usr/bin/env bash
# Gives the agent service its sign-in at Keycloak.
# Keycloak makes the client secret. This fetches it and puts it in a Kubernetes Secret for the agent service,
# and on a Keycloak installed before the agent services existed it first adds what they need.
# Run it through scripts/with-cluster.sh, which knows how to reach Keycloak:  make cluster-agent-client
set -euo pipefail

secret="$(python3 "$(dirname "$0")/../identity/agent_client.py")"
[ -n "$secret" ] || { echo "Keycloak gave no secret for the agent service." >&2; exit 1; }
# Through a pipe, so the secret never appears in a command line.
printf '%s' "$secret" | kubectl -n agents create secret generic agents-client --from-file=secret=/dev/stdin \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
echo "The agent service has its sign-in."
