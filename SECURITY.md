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

On a cluster (`identity/k8s/`, `clusters/`, `argocd/`):

- Keycloak runs in production mode. It answers on https only, and plain http is switched off.
- Users and settings are in PostgreSQL on a disk of its own. CI restarts the database and Keycloak and checks that nothing was lost.
- The admin password, the database password and the certificate are made inside the cluster from new random values. They are never in Git, and a password never appears in a command line.
- The local certificate authority's private key is deleted as soon as Keycloak's certificate is signed.
- Every pod runs as a normal user, with a read-only file system, no extra privileges and the default seccomp profile. The namespace enforces the `restricted` pod security standard, so Kubernetes refuses a pod that asks for more.
- Network policy: only Keycloak reaches the database and the mail catcher. Nothing in the cluster reaches Keycloak's health port. CI starts a pod that is not Keycloak and checks that the database refuses it.
- The console runs in its own namespace under the same rules: a normal user, a read-only file system, the `restricted` standard. Nothing in the cluster may connect to it. Its session key is made inside the cluster and is never in Git.
- Argo CD has one project for each of the two applications. Each may read this repository only and write to its own namespace only. A change made by hand on the cluster is undone.

In the repository:

- `identity/.env` (the admin password) and `identity/users.csv` (your real users) are ignored by Git.
- The local stack listens on this machine only. By default every email goes to a local mail catcher.
- Every GitHub Action and shared workflow is pinned to a full commit. The lint tool is pinned by version and checksum.

On every pull request, `ci` runs the script against a real Keycloak on Docker and on a kind cluster, and `security` runs the shared checks from `aegis-pipelines`: zizmor, gitleaks over the full history, Trivy, Bandit, pip-audit and CodeQL.

## What is not covered yet

- The laptop stack (`make up`) is Keycloak's dev mode: plain HTTP and a file database. Do not expose it to a network.
- The cluster install is set up for kind only. Its certificate comes from a local authority that browsers do not know, and it is renewed by hand once a year.
- One PostgreSQL pod, no copies and no backups. Keycloak's database user owns that whole database server, and the connection between the two is not encrypted. It stays inside the namespace.
- The Secrets are ordinary Kubernetes Secrets. Whether they are encrypted on disk depends on the cluster.
- The network policy limits who may connect to the pods. It does not limit where the pods may connect to.
- The first admin account is the one Keycloak creates at start. Keycloak advises replacing it with a personal admin account and deleting it.
- On kind you reach the console over plain http on localhost, through a port-forward. Serving it on https under a real name comes with a real cluster.
- The four container images are pinned by version tag, not by digest.
- The users script signs in as the Keycloak admin. A dedicated account that can only manage users would be tighter.
- Branch protection on `main` is set in the repository settings by the owner, not from code.
