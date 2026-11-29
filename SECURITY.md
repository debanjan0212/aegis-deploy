# Security

## Report a problem

Use "Report a vulnerability" on this repository's Security tab. That opens a private report that only the maintainer can see. Please do not open a public issue for a security problem.

## What is enforced

In the realm (`identity/realm.json`):

- People cannot register themselves. Every account is created by an admin or by the users script.
- Passwords have at least 12 characters and cannot be the username or the email address.
- Repeated wrong passwords lock the account for a while.
- Sign-ins and admin actions are recorded.
- The console's sign-in client holds no secret, uses PKCE, and has password sign-in switched off.
- A token issued to the console carries four roles at most: manage users, view users, query users, query groups. Someone who holds more in Keycloak does not bring it into the console.
- Opening the invite link is what proves an email address. Nobody can set a password without the email.
- Members of `admin` can manage users. Members of `read` are refused. CI signs in as one of each and checks both.

In the users script (`identity/add_users.py`):

- The admin password comes from the environment or a prompt. It is never a command-line argument and never written to a file.
- It refuses plain `http` to any machine other than this one.
- It checks the whole file before it creates anyone, and it never deletes anyone.
- New users choose their own password through an emailed link. The script never sees, sets or prints a user's password.

In the repository:

- `identity/.env` (the admin password) and `identity/users.csv` (your real users) are ignored by Git.
- The local stack listens on this machine only. By default every email goes to a local mail catcher.
- Every GitHub Action and shared workflow is pinned to a full commit. The lint tool is pinned by version and checksum.

On every pull request, `ci` runs the script against a real Keycloak and `security` runs the shared checks from `aegis-pipelines`: zizmor, gitleaks over the full history, Trivy, Bandit, pip-audit and CodeQL.

## What is not covered yet

- The local stack is Keycloak's dev mode: plain HTTP and a file database. Do not expose it to a network. The cluster install is not in this repository yet.
- The two container images are pinned by version tag, not by digest.
- The users script signs in as the Keycloak admin. A dedicated account that can only manage users would be tighter.
- Branch protection on `main` is set in the repository settings by the owner, not from code.
