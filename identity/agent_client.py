#!/usr/bin/env python3
"""Make sure Keycloak has what the agent services need, and put the agent service's client secret into the cluster.

What it makes sure of, taking the definitions from realm.json so there is one place that says what they are:
  - the client `aegis-agents`, which the agent service signs in with (only as itself, never for a person),
  - the mapper that puts the audience `aegis-api` into tokens from `aegis-web` and `aegis-agents`.

A Keycloak installed from today's realm.json already has both. One installed earlier does not, and Keycloak
never re-reads realm.json for a realm that exists, so this script adds what is missing. It changes nothing else.

The secret is made by Keycloak. This script hands it to kubectl on standard input, which stores it as the
Secret `agents-client`. It is never printed and never part of a command line.
Settings come from the environment, as for add_users.py. Run it with: make cluster-agent-client
"""

from __future__ import annotations

import getpass
import json
import os
import subprocess  # nosec B404 - runs kubectl, with fixed arguments
import sys
from pathlib import Path

from add_users import Keycloak

REALM_FILE = Path(__file__).with_name("realm.json")
MAPPER, AGENTS, CLIENTS_WITH_THE_AUDIENCE = "aegis-api audience", "aegis-agents", ("aegis-web", "aegis-agents")


def say(text: str) -> None:
    print(text, file=sys.stderr)


def ensure(keycloak: Keycloak, wanted_clients: list[dict]) -> str:
    """Add what is missing and return the agent service's client secret."""
    wanted = {client["clientId"]: client for client in wanted_clients}
    ids = {}
    for name in CLIENTS_WITH_THE_AUDIENCE:
        _, found, _ = keycloak._call("GET", f"/clients?clientId={name}")
        if not found and name == AGENTS:
            keycloak._call("POST", "/clients", json_body=wanted[AGENTS])
            say(f"created the client {AGENTS}")
            _, found, _ = keycloak._call("GET", f"/clients?clientId={name}")
        if not found:
            raise RuntimeError(f"Keycloak has no client named {name}. Was the realm imported from identity/realm.json?")
        ids[name] = found[0]["id"]
        _, mappers, _ = keycloak._call("GET", f"/clients/{ids[name]}/protocol-mappers/models")
        if not any(mapper["name"] == MAPPER for mapper in mappers or []):
            mapper = next(m for m in wanted[name]["protocolMappers"] if m["name"] == MAPPER)
            keycloak._call("POST", f"/clients/{ids[name]}/protocol-mappers/models", json_body=mapper)
            say(f"added the aegis-api audience to tokens from {name}")
    _, secret, _ = keycloak._call("GET", f"/clients/{ids[AGENTS]}/client-secret")
    if not (secret or {}).get("value"):
        raise RuntimeError(f"Keycloak gave no secret for {AGENTS}")
    return secret["value"]


def store(secret: str) -> None:
    """Keep the secret in the cluster, for the agent service to mount. kubectl reads it from standard input."""
    make = ["kubectl", "-n", "agents", "create", "secret", "generic", "agents-client", "--from-file=secret=/dev/stdin"]
    make += ["--dry-run=client", "-o", "yaml"]
    try:
        manifest = subprocess.run(make, input=secret, capture_output=True, text=True, check=True).stdout  # noqa: S603  # nosec B603
        subprocess.run(["kubectl", "apply", "-f", "-"], input=manifest, capture_output=True, text=True, check=True)  # noqa: S603, S607  # nosec B603 B607
    except subprocess.CalledProcessError as failed:
        raise RuntimeError(f"kubectl could not store the agent service's sign-in: {failed.stderr.strip()[:300]}") from None


def main() -> int:
    try:
        keycloak = Keycloak(
            os.environ.get("KEYCLOAK_URL", "http://localhost:8080"),
            os.environ.get("KEYCLOAK_REALM", "aegis"),
            os.environ.get("KEYCLOAK_ADMIN_USER", "admin"),
            os.environ.get("KEYCLOAK_ADMIN_PASSWORD") or getpass.getpass("Keycloak admin password: "),
        )
        store(ensure(keycloak, json.loads(REALM_FILE.read_text())["clients"]))
    except (OSError, ValueError, RuntimeError) as problem:
        say(str(problem))
        return 2
    say("The agent service has its sign-in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
