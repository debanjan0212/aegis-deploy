"""Runs add_users.py against the real Keycloak started by `make up`, and checks what Keycloak and the mail catcher hold.

    make up && make e2e

It uses example.com addresses only, and every email it causes lands in the local mail catcher.
"""

import json
import os
import secrets
import subprocess  # nosec B404
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "identity"))

from add_users import Keycloak  # noqa: E402

URL = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
HEADER = "email,first_name,last_name,group\n"
ADMIN, READER, MOVER = "e2e-admin@example.com", "e2e-reader@example.com", "e2e-mover@example.com"


def add_users(rows: str, *flags: str) -> subprocess.CompletedProcess:
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as file:
        file.write(HEADER + rows)
    command = [sys.executable, str(ROOT / "identity" / "add_users.py"), file.name, *flags]
    # Our own script, a fixed argument list, no shell.
    result = subprocess.run(command, capture_output=True, text=True)  # nosec B603
    print(result.stdout + result.stderr, end="")
    return result


def emails_caught() -> list[str]:
    with urllib.request.urlopen(f"{MAILPIT}/api/v1/messages", timeout=10) as response:  # nosec B310
        return sorted(to["Address"] for message in json.load(response)["messages"] for to in message["To"])


def status_of_user_listing(keycloak: Keycloak, email: str, password: str) -> int:
    """Sign in as an ordinary user and ask Keycloak for the user list. 200 means allowed, 403 means refused."""
    form = {"grant_type": "password", "client_id": "admin-cli", "username": email, "password": password}
    _, answer, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form)
    status, _, _ = keycloak._send("GET", "/admin/realms/aegis/users", token=answer["access_token"], allow=(403,))
    return status


def check(condition: bool, what: str) -> None:
    print(("ok    " if condition else "FAIL  ") + what)
    if not condition:
        sys.exit(1)


def main() -> None:
    keycloak = Keycloak(URL, "aegis", os.environ.get("KEYCLOAK_ADMIN_USER", "admin"), os.environ["KEYCLOAK_ADMIN_PASSWORD"])
    rows = f"{ADMIN},Asha,Rao,admin\n{READER},Ravi,Kumar,read\n{MOVER},Meera,Nair,read\n"

    print("\n-- a dry run changes nothing")
    check(add_users(rows, "--dry-run").returncode == 0, "dry run exits 0")
    check(keycloak.find_user(ADMIN) is None, "no user was created")

    print("\n-- the first real run creates the users, puts them in their groups and emails them")
    check(add_users(rows).returncode == 0, "run exits 0")
    ids = {email: keycloak.find_user(email) for email in (ADMIN, READER, MOVER)}
    check(all(ids.values()), "all three users exist")
    check(keycloak.groups_of(ids[ADMIN]) == {"admin"}, "the admin is in admin only")
    check(keycloak.groups_of(ids[READER]) == {"read"}, "the reader is in read only")
    check(emails_caught() == sorted(ids), "each user got exactly one invite email")

    print("\n-- a second run changes nothing and sends no second email")
    check(add_users(rows).returncode == 0, "run exits 0")
    check(len(emails_caught()) == 3, "still three emails")

    print("\n-- changing the group in the file moves the user")
    check(add_users(rows.replace(f"{MOVER},Meera,Nair,read", f"{MOVER},Meera,Nair,admin")).returncode == 0, "run exits 0")
    check(keycloak.groups_of(ids[MOVER]) == {"admin"}, "the mover is now in admin only")

    print("\n-- a bad file is refused before anything is created")
    check(add_users("e2e-nobody@example.com,No,Body,owner\n").returncode == 2, "run exits 2")
    check(keycloak.find_user("e2e-nobody@example.com") is None, "the user in the bad file was not created")

    print("\n-- the groups mean what they say: an admin can manage users in Keycloak, a reader cannot")
    password = secrets.token_urlsafe(18)
    for email in (ADMIN, READER):
        # Stand in for the user clicking the invite link and choosing a password.
        keycloak._call("PUT", f"/users/{ids[email]}", json_body={"emailVerified": True, "requiredActions": []})
        keycloak._call("PUT", f"/users/{ids[email]}/reset-password", json_body={"type": "password", "value": password, "temporary": False})
    check(status_of_user_listing(keycloak, ADMIN, password) == 200, "a member of admin can list users")
    check(status_of_user_listing(keycloak, READER, password) == 403, "a member of read is refused")

    print("\n-- the console's client is set up for the browser sign-in")
    _, clients, _ = keycloak._call("GET", "/clients?" + urllib.parse.urlencode({"clientId": "aegis-web"}))
    client = clients[0]
    check(client["publicClient"] and not client["directAccessGrantsEnabled"], "aegis-web is a public client with password sign-in off")

    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
