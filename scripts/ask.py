#!/usr/bin/env python3
"""Ask the agents a question from a terminal and print every step as the flight recorder has it.

It signs in as the agent service itself, so it can ask and read. It cannot approve a change: that takes a
person in the admin group. Run it through scripts/with-cluster.sh:   make cluster-ask Q="..."
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "identity"))

import agent_client  # noqa: E402
from add_users import Keycloak  # noqa: E402

ENDED = ("done", "failed", "refused", "waiting_for_a_person")


def call(url: str, token: str, body: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}", "X-Aegis-Tenant": "default", "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310 - the address comes from with-cluster.sh
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310  # nosec B310
            return json.load(response)
    except urllib.error.HTTPError as refused:
        raise RuntimeError(f"{url} answered {refused.code}: {refused.read().decode(errors='replace')[:300]}") from None


def main() -> int:
    question = " ".join(sys.argv[1:]).strip()
    agents, clio = os.environ.get("AGENTS_URL"), os.environ.get("CLIO_URL")
    if not question:
        print('Give a question:  make cluster-ask Q="What is running in the demo namespace?"', file=sys.stderr)
        return 2
    if not agents or not clio:
        print("The agent services are not running yet. Try: make cluster-status", file=sys.stderr)
        return 2
    try:
        keycloak = Keycloak(os.environ["KEYCLOAK_URL"], "aegis", os.environ["KEYCLOAK_ADMIN_USER"], os.environ["KEYCLOAK_ADMIN_PASSWORD"])
        secret = agent_client.ensure(keycloak, json.loads(agent_client.REALM_FILE.read_text())["clients"])
        form = {"grant_type": "client_credentials", "client_id": "aegis-agents", "client_secret": secret}
        _, tokens, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form)
        token = tokens["access_token"]
        run_id = call(f"{agents}/v1/asks", token, {"question": question})["run_id"]
        shown = 0
        for _ in range(180):
            run = call(f"{clio}/v1/runs/{run_id}", token)
            for event in run["events"][shown:]:
                print(f"{event['seq']:>2}. {event['kind']:<15} {event['text']}")
            shown = len(run["events"])
            if run["run"]["status"] in ENDED:
                break
            time.sleep(1)
    except (KeyError, OSError, RuntimeError) as problem:
        print(problem, file=sys.stderr)
        return 1
    status = run["run"]["status"]
    print(f"\nRun {run_id}: {status}. The record is {'intact' if run['intact'] else 'NOT intact'}.")
    if status == "waiting_for_a_person":
        print("It is waiting for an admin to approve the change. That is done in the console, not from here.")
    return 0 if status == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
