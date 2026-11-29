"""The decisions agent_client.py makes, tried against a Keycloak that is only a dictionary. The real one is in e2e.py."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "identity"))

import agent_client  # noqa: E402

WANTED = json.loads((ROOT / "identity" / "realm.json").read_text())["clients"]


class Pretend:
    """Answers the five admin calls the script makes, and remembers what it was asked to create."""

    def __init__(self, clients: dict[str, list[str]]) -> None:
        self.clients = {name: list(mappers) for name, mappers in clients.items()}
        self.created = []

    def _call(self, method, path, json_body=None):
        if path.startswith("/clients?clientId="):
            name = path.split("=")[1]
            return 200, ([{"id": f"id-{name}"}] if name in self.clients else []), None
        if method == "POST" and path == "/clients":
            self.clients[json_body["clientId"]] = [mapper["name"] for mapper in json_body["protocolMappers"]]
            self.created.append(("client", json_body["clientId"]))
            return 201, None, None
        name = path.split("/")[2].removeprefix("id-")
        if path.endswith("/protocol-mappers/models"):
            if method == "GET":
                return 200, [{"name": mapper} for mapper in self.clients[name]], None
            self.clients[name].append(json_body["name"])
            self.created.append(("mapper", name))
            return 201, None, None
        if path.endswith("/client-secret"):
            return 200, {"type": "secret", "value": f"made-by-keycloak-for-{name}"}, None
        raise AssertionError(f"unexpected call {method} {path}")


class AgentClient(unittest.TestCase):
    def test_a_keycloak_installed_from_todays_realm_file_needs_nothing_added(self):
        keycloak = Pretend({"aegis-web": ["groups", agent_client.MAPPER], "aegis-agents": [agent_client.MAPPER]})
        self.assertEqual(agent_client.ensure(keycloak, WANTED), "made-by-keycloak-for-aegis-agents")
        self.assertEqual(keycloak.created, [])

    def test_a_keycloak_installed_earlier_gets_the_client_and_the_audience(self):
        keycloak = Pretend({"aegis-web": ["groups"]})
        agent_client.ensure(keycloak, WANTED)
        self.assertEqual(keycloak.created, [("mapper", "aegis-web"), ("client", "aegis-agents")])
        self.assertEqual(agent_client.ensure(keycloak, WANTED), "made-by-keycloak-for-aegis-agents")
        self.assertEqual(len(keycloak.created), 2, "running it again adds nothing")

    def test_a_realm_that_is_not_ours_is_an_error_not_a_guess(self):
        with self.assertRaisesRegex(RuntimeError, "no client named aegis-web"):
            agent_client.ensure(Pretend({}), WANTED)

    def test_the_realm_file_keeps_the_agent_client_a_service_only_with_no_secret_in_git(self):
        agents = next(client for client in WANTED if client["clientId"] == "aegis-agents")
        self.assertTrue(agents["serviceAccountsEnabled"])
        self.assertFalse(agents["standardFlowEnabled"] or agents["directAccessGrantsEnabled"] or agents["publicClient"])
        self.assertNotIn("secret", agents)
        for client in WANTED:
            mapper = next(m for m in client["protocolMappers"] if m["name"] == agent_client.MAPPER)
            self.assertEqual(mapper["config"]["included.custom.audience"], "aegis-api")


if __name__ == "__main__":
    unittest.main()
