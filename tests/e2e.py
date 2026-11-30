"""Runs add_users.py against a real Keycloak, and checks what Keycloak and the mail catcher hold.

    make up && make e2e      the Keycloak on this machine
    make cluster-e2e         the Keycloak on a cluster, then again after restarting it and its database

It uses example.com addresses only, and every email it causes lands in the mail catcher.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import subprocess  # nosec B404
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "identity"))

import agent_client  # noqa: E402
from add_users import Keycloak  # noqa: E402

URL = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
# Set when the console runs next to this Keycloak, which is the case on a cluster.
CONSOLE = os.environ.get("CONSOLE_URL")
# Set when the agent services run on the cluster too.
AGENTS, CLIO = os.environ.get("AGENTS_URL"), os.environ.get("CLIO_URL")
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


def console_session(email: str, password: str) -> tuple[urllib.request.OpenerDirector, str]:
    """Signs in at the console the way a browser does. Returns the signed-in browser and the page it lands on."""
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    # The console sends the browser to Keycloak, so this is Keycloak's sign-in page.
    page = browser.open(f"{CONSOLE}/auth/login", timeout=20).read().decode()
    form = re.search(r'<form[^>]*action="([^"]+)"', page).group(1)
    fields = urllib.parse.urlencode({"username": email, "password": password}).encode()
    # Keycloak sends the browser back to the console, which trades the code for tokens and shows Overview.
    return browser, browser.open(html.unescape(form), data=fields, timeout=20).read().decode()


def sign_in_at_console(email: str, password: str) -> tuple[str, str]:
    """Signs in at the console. Returns the page it lands on, and the People page."""
    browser, landed = console_session(email, password)
    return landed, browser.open(f"{CONSOLE}/people", timeout=20).read().decode()


def press(browser: urllib.request.OpenerDirector, address: str, marker: str, fields: dict[str, str]) -> tuple[str, str]:
    """Sends the form that holds `marker` on a console page, the way a browser with JavaScript off does.

    The hidden fields the page put in the form go along, as they would from a browser. Returns the address and page it ends on.
    """
    page = browser.open(address, timeout=20).read().decode()
    form = next((found for found in re.findall(r"<form\b.*?</form>", page, re.DOTALL) if marker in found), None)
    if form is None:
        return address, page
    sent = {}
    for tag in re.findall(r"<input\b[^>]*>", form):
        name, value = re.search(r'name="([^"]*)"', tag), re.search(r'value="([^"]*)"', tag)
        if 'type="hidden"' in tag and name:
            sent[html.unescape(name.group(1))] = html.unescape(value.group(1)) if value else ""
    edge = secrets.token_hex(16)
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n' for name, value in (sent | fields).items()]
    headers = {"Content-Type": f"multipart/form-data; boundary={edge}", "Origin": CONSOLE}
    request = urllib.request.Request(address, data=("".join(parts) + f"--{edge}--\r\n").encode(), headers=headers)  # noqa: S310
    with browser.open(request, timeout=40) as response:  # nosec B310 - the console's own address
        return response.geturl(), response.read().decode()


def watch(browser: urllib.request.OpenerDirector, address: str, until: tuple[str, ...], seconds: int = 90) -> tuple[str, str]:
    """Reloads a run's page in the console until its state is one of `until`. Returns the state and the page."""
    deadline = time.monotonic() + seconds
    while True:
        page = browser.open(address, timeout=20).read().decode()
        state = re.search(r'class="state ([a-z_]+)"', page)
        if (state and state.group(1) in until) or time.monotonic() > deadline:
            return (state.group(1) if state else ""), page
        time.sleep(1)


def status_of_user_listing(keycloak: Keycloak, email: str, password: str) -> int:
    """Sign in as an ordinary user and ask Keycloak for the user list. 200 means allowed, 403 means refused."""
    form = {"grant_type": "password", "client_id": "admin-cli", "username": email, "password": password}
    _, answer, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form)
    status, _, _ = keycloak._send("GET", "/admin/realms/aegis/users", token=answer["access_token"], allow=(403,))
    return status


def claims_of(token: str) -> dict:
    """What a token says, without checking its signature. The services do the checking; this is for looking."""
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class _Landed(Exception):
    """Keycloak sent the browser back to the console with a code. The address is the message."""


class _StopAtTheConsole(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith("http://localhost:3000/"):
            raise _Landed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def person_token(keycloak: Keycloak, email: str, password: str) -> str:
    """Signs a person in the way the console does (a code, with PKCE) and returns the access token Keycloak gives."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    redirect = "http://localhost:3000/auth/callback"
    asked = {"client_id": "aegis-web", "response_type": "code", "scope": "openid", "redirect_uri": redirect, "state": "e2e"}
    asked |= {"code_challenge": challenge, "code_challenge_method": "S256"}
    cookies = http.cookiejar.CookieJar()
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies), _StopAtTheConsole())
    page = browser.open(f"{URL}/realms/aegis/protocol/openid-connect/auth?{urllib.parse.urlencode(asked)}", timeout=20).read().decode()
    # Keycloak marks its cookies Secure. A real browser still sends those to http://localhost; this one needs telling.
    for cookie in cookies:
        cookie.secure = False
    form = re.search(r'<form[^>]*action="([^"]+)"', page).group(1)
    try:
        browser.open(html.unescape(form), data=urllib.parse.urlencode({"username": email, "password": password}).encode(), timeout=20)
    except _Landed as landed:
        code = urllib.parse.parse_qs(urllib.parse.urlparse(str(landed)).query)["code"][0]
    else:
        raise RuntimeError(f"Keycloak did not send {email} back to the console after the password")
    form = {"grant_type": "authorization_code", "client_id": "aegis-web", "code": code, "redirect_uri": redirect, "code_verifier": verifier}
    _, tokens, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form)
    return tokens["access_token"]


def call(url: str, token: str = "", body: dict | None = None) -> tuple[int, dict]:
    """One JSON call to an agent service. Returns the status and the answer, also when the answer is a refusal."""
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # nosec B310 - an address from our own settings
            return response.status, json.load(response)
    except urllib.error.HTTPError as refused:
        return refused.code, json.loads(refused.read() or b"{}")


def follow(run_id: str, token: str, until: tuple[str, ...], seconds: int = 90) -> dict:
    """Read a run from the flight recorder until it reaches one of the given states."""
    deadline = time.monotonic() + seconds
    while True:
        status, run = call(f"{CLIO}/v1/runs/{run_id}", token)
        if status == 200 and run["run"]["status"] in until:
            return run
        if time.monotonic() > deadline:
            raise RuntimeError(f"run {run_id} never reached {' or '.join(until)}. Last seen: {status} {run}")
        time.sleep(1)


def restarted_at() -> str:
    path = r"{.spec.template.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}"
    command = ["kubectl", "-n", "demo", "get", "deployment", "hello", "-o", f"jsonpath={path}"]
    done = subprocess.run(command, capture_output=True, text=True, check=True)  # nosec B603 B607 - a fixed command
    return done.stdout.strip()


def agents(keycloak: Keycloak, password: str) -> None:
    """The agent services on the cluster, used the way the console will use them, with real sign-ins."""
    print("\n-- the agent services answer a question by looking at the cluster")
    reader, admin = person_token(keycloak, READER, password), person_token(keycloak, ADMIN, password)
    check("aegis-api" in claims_of(reader)["aud"], "a person's token from the console's sign-in is made out to the agent services")
    check(call(f"{AGENTS}/v1/asks", body={"question": "hello"})[0] == 401, "a question with no sign-in is refused")
    status, started = call(f"{AGENTS}/v1/asks", reader, {"question": "What is running in the demo namespace?"})
    check(status == 202, "a reader may ask a question")
    run = follow(started["run_id"], reader, ("done", "failed", "refused"))
    kinds = [event["kind"] for event in run["events"]]
    check(run["run"]["status"] == "done" and "hello-" in run["run"]["answer"], "the answer names the pod that is really running in demo")
    check(
        kinds == ["asked", "model", "tool_call", "verdict", "tool_result", "model", "answer"],
        "every step is in the flight recorder, in order",
    )
    check(run["intact"] is True, "the record of the run is intact")
    check(run["events"][0]["actor"] == claims_of(reader)["sub"], "the record says who asked")

    print("\n-- a change waits for an admin, and only an admin's go makes it happen")
    before = restarted_at()
    _, started = call(f"{AGENTS}/v1/asks", reader, {"question": "Please restart hello in demo"})
    run = follow(started["run_id"], reader, ("waiting_for_a_person", "done", "failed", "refused"))
    check(run["run"]["status"] == "waiting_for_a_person", "the run stops and waits for a person")
    wanted = next(event for event in run["events"] if event["kind"] == "approval_wanted")["data"]
    check(
        wanted["tool"] == "kubernetes.restart_deployment" and wanted["arguments"] == {"namespace": "demo", "name": "hello"},
        "the record shows exactly what would run",
    )
    why = [reason["why"] for reason in wanted.get("reasons", [])]
    check(
        wanted.get("risk") in ("low", "medium", "high") and 0 <= wanted.get("score", -1) <= 100 and any("starts at" in one for one in why),
        "the approver is told how risky the change is: a level, a score and the reasons",
    )
    check(any("only one copy runs" in one for one in why), "the risk knows that hello runs as a single copy")
    look = [event for event in run["events"] if event["actor"] == "janus"]
    check(
        [event["kind"] for event in look] == ["tool_call", "verdict", "tool_result"] and look[-1]["data"]["ok"] is True,
        "that fact was looked up on the cluster by the service, and the look is in the record",
    )
    decision = f"{AGENTS}/v1/runs/{started['run_id']}/decision"
    go = {"fingerprint": wanted["fingerprint"], "go": True}
    check(call(decision, reader, go)[0] == 403, "the reader who asked cannot approve it")
    check(
        call(decision, admin, {"fingerprint": "0" * 64, "go": True})[0] == 409,
        "an admin cannot approve something other than what is waiting",
    )
    check(restarted_at() == before, "nothing has been restarted so far")
    check(call(decision, admin, go)[0] == 200, "the admin says go")
    run = follow(started["run_id"], reader, ("done", "failed", "refused"))
    result = [event for event in run["events"] if event["kind"] == "tool_result"][-1]  # the first one is the look before approval
    check(
        run["run"]["status"] == "done" and result["actor"] != "janus" and result["data"]["ok"] is True,
        "the change tool accepted the signed approval and the run finished",
    )
    check(restarted_at() not in ("", before), "Kubernetes shows the deployment was restarted")
    decided = next(event for event in run["events"] if event["kind"] == "decision")
    check(decided["actor"] == claims_of(admin)["sub"] and run["intact"] is True, "the record says who approved, and is intact")

    print("\n-- people read the record and cannot write to it")
    status, runs = call(f"{CLIO}/v1/runs", reader)
    check(status == 200 and started["run_id"] in [one["id"] for one in runs["runs"]], "the reader can list the runs")
    check(call(f"{CLIO}/v1/events", reader, run["events"][0])[0] == 403, "a person cannot write to the flight recorder")


def console_asks(password: str) -> None:
    """The same two questions, this time typed into the console that runs on the cluster."""
    print("\n-- the console asks the agents, shows the run, and an admin approves a change in it")
    (reader, _), (admin, _) = console_session(READER, password), console_session(ADMIN, password)
    question = "What is running in the demo namespace?"
    address, page = press(reader, f"{CONSOLE}/ask", 'name="question"', {"question": question})
    if "/runs/" not in address:
        print("the console answered:", " ".join(re.findall(r'role="status"[^>]*>([^<]*)<', page)) or page[:600])
    check("/runs/" in address, "a question typed into the console starts a run and opens its page")
    state, page = watch(reader, address, ("done", "failed", "refused"))
    answer = re.search(r'data-testid="answer"[^>]*>([^<]*)<', page)
    check(state == "done" and bool(answer) and "hello-" in answer.group(1), "the console shows the answer, which names the pod in demo")
    check("Record intact" in page, "the console shows that the record of the run is intact")
    check(question in reader.open(f"{CONSOLE}/ask", timeout=20).read().decode(), "the Ask page lists it under recent questions")

    before = restarted_at()
    address, _ = press(reader, f"{CONSOLE}/ask", 'name="question"', {"question": "Please restart hello in demo"})
    state, page = watch(reader, address, ("waiting_for_a_person", "done", "failed", "refused"))
    check(
        state == "waiting_for_a_person" and "Only an admin can approve or refuse it" in page and 'name="fingerprint"' not in page,
        "the reader sees the change waiting, and is given no way to approve it",
    )
    check("of 100" in page and "only one copy runs" in page, "the console shows how risky the change is, with the reasons")
    check(
        bool(re.search(r"this target was already changed \d+ time\(s\) in the last hour", page)),
        "the risk remembers that the same restart was approved a moment ago",
    )
    check(restarted_at() == before, "nothing has been restarted so far")
    landed, _ = press(admin, address, 'name="fingerprint"', {"go": "yes"})
    check("notice=approved" in landed, "the admin presses Approve in the console")
    state, _ = watch(admin, address, ("done", "failed", "refused"))
    check(state == "done" and restarted_at() not in ("", before), "the run finishes and Kubernetes shows the deployment was restarted")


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

    print("\n-- the agent service has its own sign-in, and no person can use it")
    secret = agent_client.ensure(keycloak, json.loads((ROOT / "identity" / "realm.json").read_text())["clients"])
    form = {"grant_type": "client_credentials", "client_id": "aegis-agents", "client_secret": secret}
    _, tokens, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form)
    service = claims_of(tokens["access_token"])
    check(service["azp"] == "aegis-agents" and "aegis-api" in service["aud"], "its token names it and is made out to the agent services")
    check("groups" not in service, "its token carries no group, so it can never pass as an admin")
    form = {"grant_type": "password", "client_id": "aegis-agents", "client_secret": secret, "username": ADMIN, "password": password}
    status, _, _ = keycloak._send("POST", "/realms/aegis/protocol/openid-connect/token", form=form, allow=(400, 401))
    check(status in (400, 401), "a person's password cannot be traded for a token through it")

    if CONSOLE:
        print("\n-- the console next to this Keycloak signs people in and manages them")
        landed, people = sign_in_at_console(ADMIN, password)
        check("Your access" in landed and ADMIN in landed, "the admin signs in at the console and lands on Overview")
        check(READER in people and MOVER in people, "People lists the users, which the console reads from Keycloak")
        landed, people = sign_in_at_console(READER, password)
        check(READER in landed and "Only an admin can manage people" in people, "the reader signs in and is refused on People")

    if AGENTS:
        agents(keycloak, password)
    if AGENTS and CONSOLE:
        console_asks(password)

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
