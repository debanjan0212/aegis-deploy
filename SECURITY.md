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

### The agent services on a cluster

- **Who may talk to whom is a network rule.** In the `agents` namespace nothing is reachable by default. The tools and
  the model router answer the agent service only. The console may reach the agent service and the flight recorder.
  `make cluster-e2e` starts a pod that is not the agent service and checks it gets no answer from the change tool.
- **Two Kubernetes accounts.** The read copy of the tools may `get` and `list` pods, logs, events and deployments in
  `demo`, and applications in `argocd`. The change copy may `patch` deployments in `demo`. Neither can read a Secret
  anywhere. No other pod in the namespace has a Kubernetes token at all.
- **The approval key is split.** The private half is a Secret mounted only in the agent service. The change tool gets
  the public half, as a ConfigMap, and so can check an approval and never make one. Both are made on the cluster by
  `scripts/cluster-secrets.sh`; the private half goes from `openssl` to `kubectl` through a pipe and never touches a disk.
- **The agent service's sign-in is made by Keycloak**, fetched by a script and handed to `kubectl` on standard input,
  which stores it as a Secret. It is never printed, not in Git and not in the realm file. The client can only sign in as itself: a person's password cannot be traded through it, and
  its token carries no group, so it can never pass as an admin. `make e2e` checks both against a real Keycloak.
- **Every token names its audience.** Tokens from the console's sign-in and from the agent service carry `aegis-api`,
  and every service refuses a token without it.
- **The policy is a file in Git**, `clusters/kind/agents/policy.yaml`: reading in `demo`, one change (restart) in
  `demo`, and a list of namespaces no change may name. The agent service and the tools both enforce it.
- **Pods run as on the rest of the cluster:** not root, read-only files, no added rights, in a namespace that
  refuses anything else.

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
- **The agent services talk plain HTTP to each other** inside their namespace. A token could be read by someone who
  can already watch traffic on a node. Encryption between pods needs a service mesh or per-service certificates.
- **The Argo CD project for the agents may create things in `argocd`** (it needs one Role there, so the tools can
  list applications). It cannot create Argo CD's own objects there, but it is wider than the other two projects.
- **The stand-in model is not a model.** It shows the path works. It says nothing about how a real model behaves.
- **On kind the services trust only the local certificate authority**, so the model router could not reach a cloud
  model from there. A real cluster with a public certificate does not have this limit.
