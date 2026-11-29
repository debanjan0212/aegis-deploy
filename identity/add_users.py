#!/usr/bin/env python3
"""Create users in Keycloak from a CSV file and put each one in the admin or the read group.

    python3 identity/add_users.py identity/users.csv --dry-run   # show what would happen
    python3 identity/add_users.py identity/users.csv             # do it

It is safe to run again. Existing users are not created twice and get no second email.
A user whose group changed in the file is moved. Nobody is ever deleted.

Each new user gets an email with a link to set their own password. If Keycloak has no mail
server, the script sets a temporary password and prints it once, for you to pass on.

Needs Python 3.11 or newer and nothing else. Settings come from the environment:

    KEYCLOAK_URL             default http://localhost:8080
    KEYCLOAK_REALM           default aegis
    KEYCLOAK_ADMIN_USER      default admin
    KEYCLOAK_ADMIN_PASSWORD  asked for when it is not set
"""

import argparse
import csv
import getpass
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

GROUPS = ("admin", "read")
COLUMNS = ["email", "first_name", "last_name", "group"]
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
INVITE_VALID_SECONDS = 3 * 24 * 60 * 60
TOKEN_FRESH_SECONDS = 30  # Keycloak's admin tokens last 60 seconds by default


@dataclass(frozen=True)
class User:
    email: str
    first_name: str
    last_name: str
    group: str


def read_users(path: str) -> list[User]:
    """Read and check the whole file before anything is created, so a typo on line 40 stops the run at line 1."""
    users: list[User] = []
    problems: list[str] = []
    seen: set[str] = set()

    with open(path, newline="", encoding="utf-8-sig") as file:  # utf-8-sig copes with files saved from Excel
        reader = csv.DictReader(file)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"The first line of {path} must be exactly: {','.join(COLUMNS)}")

        for line, row in enumerate(reader, start=2):
            value = {column: (row.get(column) or "").strip() for column in COLUMNS}
            email = value["email"].lower()

            if not EMAIL.fullmatch(email):
                problems.append(f"line {line}: '{email}' is not an email address")
            if email in seen:
                problems.append(f"line {line}: {email} is in the file twice")
            if value["group"] not in GROUPS:
                problems.append(f"line {line}: group is '{value['group']}', it must be admin or read")
            if not value["first_name"] or not value["last_name"]:
                problems.append(f"line {line}: first_name and last_name are both needed")

            seen.add(email)
            users.append(User(email, value["first_name"], value["last_name"], value["group"]))

    if problems:
        raise ValueError("\n".join(problems))
    if not users:
        raise ValueError(f"{path} has no users in it")
    return users


def check_url(url: str) -> None:
    """Refuse to send the admin password anywhere it could be read on the way."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"):
        return
    raise ValueError(
        f"KEYCLOAK_URL is {url}. Use https, or reach Keycloak on localhost through a port-forward. "
        "Plain http to another machine would send the admin password unprotected."
    )


class Keycloak:
    """The few Keycloak admin calls this script needs."""

    def __init__(self, url: str, realm: str, admin_user: str, admin_password: str) -> None:
        check_url(url)
        self.url = url.rstrip("/")
        self.realm_path = f"/admin/realms/{urllib.parse.quote(realm)}"
        self._login = {"grant_type": "password", "client_id": "admin-cli", "username": admin_user, "password": admin_password}
        self._token = ""
        self._token_time = 0.0

    def _send(self, method: str, path: str, *, json_body=None, form=None, token="", allow=()):
        headers = {"Accept": "application/json"}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        # check_url allowed only http and https, so neither line below can be pointed at a local file.
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosec B310
                text = response.read().decode()
                return response.status, (json.loads(text) if text else None), response.headers
        except urllib.error.HTTPError as error:
            if error.code in allow:
                return error.code, None, error.headers
            detail = error.read().decode(errors="replace")[:300]
            raise RuntimeError(f"Keycloak answered {error.code} to {method} {path}: {detail}") from None
        except urllib.error.URLError as error:
            raise RuntimeError(f"Cannot reach Keycloak at {self.url} ({error.reason}). Is it running?") from None

    def _call(self, method: str, path: str, **kwargs):
        if time.monotonic() - self._token_time > TOKEN_FRESH_SECONDS:
            _, answer, _ = self._send("POST", "/realms/master/protocol/openid-connect/token", form=self._login)
            self._token = answer["access_token"]
            self._token_time = time.monotonic()
        return self._send(method, self.realm_path + path, token=self._token, **kwargs)

    def has_mail_server(self) -> bool:
        _, realm, _ = self._call("GET", "")
        return bool((realm.get("smtpServer") or {}).get("host"))

    def group_ids(self) -> dict[str, str]:
        _, groups, _ = self._call("GET", "/groups")
        ids = {group["name"]: group["id"] for group in groups if group["name"] in GROUPS}
        missing = [name for name in GROUPS if name not in ids]
        if missing:
            raise RuntimeError(f"Keycloak has no group named {' or '.join(missing)}. Was the realm imported from identity/realm.json?")
        return ids

    def find_user(self, email: str) -> str | None:
        query = urllib.parse.urlencode({"email": email, "exact": "true"})
        _, found, _ = self._call("GET", f"/users?{query}")
        return found[0]["id"] if found else None

    def create_user(self, user: User) -> str | None:
        """Returns the new user's id, or None when the user is already there."""
        body = {
            "username": user.email,
            "email": user.email,
            "firstName": user.first_name,
            "lastName": user.last_name,
            "enabled": True,
            "requiredActions": ["UPDATE_PASSWORD"],
        }
        status, _, headers = self._call("POST", "/users", json_body=body, allow=(409,))
        return None if status == 409 else headers["Location"].rsplit("/", 1)[-1]

    def groups_of(self, user_id: str) -> set[str]:
        _, groups, _ = self._call("GET", f"/users/{user_id}/groups")
        return {group["name"] for group in groups}

    def join(self, user_id: str, group_id: str) -> None:
        self._call("PUT", f"/users/{user_id}/groups/{group_id}")

    def leave(self, user_id: str, group_id: str) -> None:
        self._call("DELETE", f"/users/{user_id}/groups/{group_id}")

    def send_invite(self, user_id: str) -> None:
        self._call("PUT", f"/users/{user_id}/execute-actions-email?lifespan={INVITE_VALID_SECONDS}", json_body=["UPDATE_PASSWORD"])

    def set_temporary_password(self, user_id: str, password: str) -> None:
        self._call("PUT", f"/users/{user_id}/reset-password", json_body={"type": "password", "value": password, "temporary": True})


def sync(keycloak: Keycloak, users: list[User], dry_run: bool) -> tuple[dict[str, str], list[str]]:
    """Bring Keycloak in line with the file.

    Returns the temporary passwords it had to set, by email, and the emails whose invite could not be sent.
    """
    group_ids = keycloak.group_ids()
    mail = keycloak.has_mail_server()
    temporary_passwords: dict[str, str] = {}
    not_invited: list[str] = []
    would = "would be " if dry_run else ""

    for user in users:
        other = next(name for name in GROUPS if name != user.group)
        user_id = keycloak.find_user(user.email)
        is_new = user_id is None

        if is_new and dry_run:
            print(f"{user.email}: would be created in {user.group}")
            continue

        if is_new:
            user_id = keycloak.create_user(user)
            if user_id is None:
                raise RuntimeError(f"{user.email}: Keycloak says this name is taken, but no user has this email. Check the user list.")
        current = set() if is_new else keycloak.groups_of(user_id)

        if not dry_run:
            if user.group not in current:
                keycloak.join(user_id, group_ids[user.group])
            if other in current:
                keycloak.leave(user_id, group_ids[other])

        if is_new and mail:
            # A second run sees this user as "already there" and sends nothing, so a failed email must not pass quietly.
            try:
                keycloak.send_invite(user_id)
                print(f"{user.email}: created in {user.group}, invite emailed")
            except RuntimeError as problem:
                not_invited.append(user.email)
                print(f"{user.email}: created in {user.group}, but the invite email failed: {problem}")
        elif is_new:
            temporary_passwords[user.email] = secrets.token_urlsafe(12)
            keycloak.set_temporary_password(user_id, temporary_passwords[user.email])
            print(f"{user.email}: created in {user.group}, temporary password set")
        elif other in current:
            print(f"{user.email}: already there, {would}moved from {other} to {user.group}")
        elif user.group not in current:
            print(f"{user.email}: already there, {would}added to {user.group}")
        else:
            print(f"{user.email}: already there, no change")

    return temporary_passwords, not_invited


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create Keycloak users from a CSV file, each in the admin or the read group.")
    parser.add_argument("file", help="CSV file with the columns " + ",".join(COLUMNS))
    parser.add_argument("--dry-run", action="store_true", help="show what would happen and change nothing")
    args = parser.parse_args(argv)

    try:
        users = read_users(args.file)
        keycloak = Keycloak(
            os.environ.get("KEYCLOAK_URL", "http://localhost:8080"),
            os.environ.get("KEYCLOAK_REALM", "aegis"),
            os.environ.get("KEYCLOAK_ADMIN_USER", "admin"),
            os.environ.get("KEYCLOAK_ADMIN_PASSWORD") or getpass.getpass("Keycloak admin password: "),
        )
        temporary_passwords, not_invited = sync(keycloak, users, args.dry_run)
    except (OSError, ValueError, RuntimeError) as problem:
        print(problem, file=sys.stderr)
        return 2

    if temporary_passwords:
        print("\nKeycloak has no mail server, so nobody was emailed.")
        print("Pass each temporary password on yourself. Keycloak makes the user change it at first sign-in.")
        for email, password in temporary_passwords.items():
            print(f"  {email}  {password}")
    if not_invited:
        print("\nThese users exist but got no email: " + ", ".join(not_invited), file=sys.stderr)
        print("Fix the mail settings, then send each one from the admin screen:", file=sys.stderr)
        print("Users, the user, Credentials, Credential reset.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
