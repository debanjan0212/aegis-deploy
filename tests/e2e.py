"""Runs add_users.py against a real Keycloak, and checks what Keycloak and the mail catcher hold.

    make up && make e2e      the Keycloak on this machine
    make cluster-e2e         the Keycloak on a cluster, then again after restarting it and its database

It uses example.com addresses only, and every email it causes lands in the mail catcher.
"""

import html
import http.cookiejar
import json
import os
import re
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
# Set when the console runs next to this Keycloak, which is the case on a cluster.
CONSOLE = os.environ.get("CONSOLE_URL")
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


def accept_invite(email: str, password: str) -> str:
    """What the invited person does: open the link in the email, press "proceed", choose a password.

    Returns the last page Keycloak showed, or the page it stopped on when there was no password form.
    """
    query = urllib.parse.urlencode({"query": f"to:{email}"})
    with urllib.request.urlopen(f"{MAILPIT}/api/v1/search?{query}", timeout=10) as response:  # nosec B310
        message_id = json.load(response)["messages"][0]["ID"]
    with urllib.request.urlopen(f"{MAILPIT}/api/v1/message/{message_id}", timeout=10) as response:  # nosec B310
        link = re.search(r"http\S+action-token\S+", json.load(response)["Text"]).group(0)

    cookies = http.cookiejar.CookieJar()
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
    page = browser.open(link, timeout=10).read().decode()
    # Keycloak marks its cookies Secure. A real browser still sends those to http://localhost; this one needs telling.
    for cookie in cookies:
        cookie.secure = False
    proceed = re.search(r'href="([^"]+)"[^>]*>[^<]*proceed', page).group(1)
    page = browser.open(html.unescape(proceed), timeout=10).read().decode()
    form = re.search(r'<form[^>]*action="([^"]+)"', page)
    if 'id="password-new"' not in page or not form:
        return page
    fields = urllib.parse.urlencode({"password-new": password, "password-confirm": password}).encode()
    return browser.open(html.unescape(form.group(1)), data=fields, timeout=10).read().decode()


def sign_in_at_console(email: str, password: str) -> tuple[str, str]:
    """Signs in at the console the way a browser does. Returns the page it lands on, and the People page."""
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    # The console sends the browser to Keycloak, so this is Keycloak's sign-in page.
    page = browser.open(f"{CONSOLE}/auth/login", timeout=20).read().decode()
    form = re.search(r'<form[^>]*action="([^"]+)"', page).group(1)
    fields = urllib.parse.urlencode({"username": email, "password": password}).encode()
    # Keycloak sends the browser back to the console, which trades the code for tokens and shows Overview.
    landed = browser.open(html.unescape(form), data=fields, timeout=20).read().decode()
    people = browser.open(f"{CONSOLE}/people", timeout=20).read().decode()
    return landed, people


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

    print("\n-- the link in the invite takes a person straight to choosing a password")
    password = secrets.token_urlsafe(18)
    for email in (ADMIN, READER):
        check("Your account has been updated" in accept_invite(email, password), f"{email} set a password from the link")
    check(len(emails_caught()) == 3, "nobody was sent a second email asking them to verify their address")

    print("\n-- the groups mean what they say: an admin can manage users in Keycloak, a reader cannot")
    check(status_of_user_listing(keycloak, ADMIN, password) == 200, "a member of admin can list users")
    check(status_of_user_listing(keycloak, READER, password) == 403, "a member of read is refused")

    print("\n-- the console's client is set up for the browser sign-in")
    _, clients, _ = keycloak._call("GET", "/clients?" + urllib.parse.urlencode({"clientId": "aegis-web"}))
    client = clients[0]
    check(client["publicClient"] and not client["directAccessGrantsEnabled"], "aegis-web is a public client with password sign-in off")
    check("kc-admin-api" in client["defaultClientScopes"], "its tokens are accepted by Keycloak's admin API")
    check(not client["fullScopeAllowed"], "its tokens carry only the roles listed for it, whatever else the person holds")

    if CONSOLE:
        print("\n-- the console next to this Keycloak signs people in and manages them")
        landed, people = sign_in_at_console(ADMIN, password)
        check("Your access" in landed and ADMIN in landed, "the admin signs in at the console and lands on Overview")
        check(READER in people and MOVER in people, "People lists the users, which the console reads from Keycloak")
        landed, people = sign_in_at_console(READER, password)
        check(READER in landed and "Only an admin can manage people" in people, "the reader signs in and is refused on People")

    print("\nAll checks passed.")


def after_restart() -> None:
    """What must still be true once Keycloak and its database have been restarted. Run it after main()."""
    keycloak = Keycloak(URL, "aegis", os.environ.get("KEYCLOAK_ADMIN_USER", "admin"), os.environ["KEYCLOAK_ADMIN_PASSWORD"])

    print("\n-- after a restart of Keycloak and its database, nothing is lost")
    ids = {email: keycloak.find_user(email) for email in (ADMIN, READER, MOVER)}
    check(all(ids.values()), "all three users are still there")
    check(keycloak.groups_of(ids[MOVER]) == {"admin"}, "the mover is still in admin")
    _, admin, _ = keycloak._call("GET", f"/users/{ids[ADMIN]}")
    check(admin["emailVerified"] and not admin["requiredActions"], "the admin still has the password they chose")
    check(len(emails_caught()) == 3, "no email was sent again")

    print("\nAll checks passed.")


if __name__ == "__main__":
    after_restart() if "--after-restart" in sys.argv else main()
