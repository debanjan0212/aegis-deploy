# aegis-deploy

What runs on the Aegis clusters, and how it is set up. Argo CD installs things from this repository.

Two pieces are here. Sign-in: Keycloak with two groups, `admin` and `read`, and a script that creates users from a file. And the console from [aegis-web](https://github.com/debanjan0212/aegis-web), where people sign in and an admin manages people from a screen. There are two ways to run them, and both cost nothing.

| Where | How | For |
|---|---|---|
| Your laptop | Docker, `make up` | Keycloak only. For trying things out, and for building the console against it |
| A cluster | Argo CD, `make cluster-up` | Keycloak in production mode (https only, PostgreSQL, data that survives restarts) and the console. Tested on a kind cluster |

![ci](https://github.com/debanjan0212/aegis-deploy/actions/workflows/ci.yml/badge.svg) ![security](https://github.com/debanjan0212/aegis-deploy/actions/workflows/security.yml/badge.svg)

```text
  identity/users.csv  --make users-->  Keycloak (realm "aegis")  --invite email-->  each new user
                                         groups: admin, read
```

## Runbook: Keycloak on your laptop, with your users

### Before you start

1. Install the tools.

   | Tool | Version | Check |
   |---|---|---|
   | Docker, running, with Compose | any recent | `docker compose version` |
   | Python | 3.11 or newer | `python3 --version` |
   | make, curl, openssl, git | any | `make --version` |

2. Keep ports 8080 and 8025 free on your machine.

3. Get the code.

   ```bash
   git clone https://github.com/debanjan0212/aegis-deploy
   cd aegis-deploy
   ```

### Do it

1. Start Keycloak. This takes about half a minute after the images are downloaded.

   ```bash
   make up
   ```

   The first run creates `identity/.env` with a new admin password. Git ignores that file. At the end it prints two addresses: the admin screen and the caught emails.

2. List your users. Copy the example and edit it: one line per person.

   ```bash
   cp identity/users.example.csv identity/users.csv
   ```

   ```csv
   email,first_name,last_name,group
   asha@example.com,Asha,Rao,admin
   ravi@example.com,Ravi,Kumar,read
   ```

   `group` is `admin` or `read`. Git ignores `identity/users.csv`, so your real addresses stay on your machine.

3. Look before you leap, then create them.

   ```bash
   make users-dry-run   # shows what would happen and changes nothing
   make users
   ```

   ```text
   asha@example.com: created in admin, invite emailed
   ravi@example.com: created in read, invite emailed
   ```

4. Read the invites at http://localhost:8025. Each one has a link where that user sets their own password. The link works for three days. Opening it also confirms the email address, so there is no second email.

### After

1. Open the admin screen at http://localhost:8080/admin. The user and password are in `identity/.env`. Choose the `aegis` realm at the top left. From here you can do by hand everything the script does:
   - Users: add, disable or delete a user, and send a password reset
   - Groups: see who is in `admin` and `read`
   - Realm settings, Email: change the mail server and test it

2. Know what the two groups allow.

   | Group | In the Aegis apps | In Keycloak |
   |---|---|---|
   | `admin` | Can change things | Can manage users, by signing in at http://localhost:8080/admin/aegis/console/ with their own account |
   | `read` | Can look and change nothing | No access to the admin screen |

   The apps read the group from the sign-in token, in a field named `groups`.

3. Add or move people later. Edit `identity/users.csv` and run `make users` again. People already there are left alone and get no second email. Someone whose group changed in the file is moved. The People page in the console ([aegis-web](https://github.com/debanjan0212/aegis-web)) does the same from a screen, one person at a time.

4. Remove someone in the admin screen. The script never deletes anyone.

5. Send real email. Copy the `SMTP_` lines from `identity/.env.example` into `identity/.env` and fill them in before the first `make up`. After that, change them in the admin screen under Realm settings, Email. Without them, every email stays in the mail catcher and nothing leaves your machine.

6. Stop it.

   ```bash
   make down    # stop, and keep users and settings
   make reset   # stop, and delete them
   ```

### Use the script on another Keycloak

The script works on any Keycloak that has the `aegis` realm from `identity/realm.json`.

```bash
export KEYCLOAK_URL=https://sso.example.com
export KEYCLOAK_ADMIN_USER=admin
python3 identity/add_users.py identity/users.csv --dry-run
python3 identity/add_users.py identity/users.csv
```

It asks for the admin password when `KEYCLOAK_ADMIN_PASSWORD` is not set. It refuses plain `http` to another machine, because that would send the password unprotected. If Keycloak has no mail server, it still creates the users, lists them, and exits with an error. You then set each one's first password in the admin screen.

### If something goes wrong

| What you see | Why | Fix |
|---|---|---|
| `port is already allocated` | Something else uses 8080 or 8025 | Stop it, then `make up` |
| `Keycloak did not start` | Keycloak failed while starting | `make logs` shows why |
| `Cannot reach Keycloak` | It is not running | `make up` |
| `Keycloak answered 401` | The password in `identity/.env` is not the one Keycloak was first started with | `make reset`, then `make up` and `make users` |
| `line 3: group is 'owner', it must be admin or read` | A typo in the users file. Nothing was created | Fix the line and run again |
| `These users exist but got no email` | Keycloak has no mail server, or it refused | Fix Realm settings, Email. Then, for each user: Users, the user, Credentials, Credential reset |
| The invite link has expired | Three days have passed | Users, the user, Credentials, Credential reset |
| All users are gone after an upgrade | A new Keycloak version in `identity/compose.yaml` starts a new container | `make users` |

## Runbook: Keycloak and the console on a cluster, through Argo CD

```text
  make cluster-up  -->  Argo CD  --reads this repository-->  namespace "identity"
                                                               Keycloak     https only, production mode
                                                               PostgreSQL   its own disk
                                                               mail catcher on kind only
                                                             namespace "console"
                                                               the console  signs people in at Keycloak
```

What is here is set up for a kind cluster, the free one on your own machine. You reach the console on http://localhost:3000 and Keycloak on https://localhost:8443, both through a port-forward. Other clusters need their own folder under `clusters/`, and that is not here yet.

### Before you start

1. Have a cluster with Argo CD on it, and `kubectl` pointing at it. [aegis-infra](https://github.com/debanjan0212/aegis-infra) makes one: follow its runbook to the end of `make apply` and `make kubeconfig`. Then check:

   ```bash
   kubectl -n argocd get pods
   ```

2. Install the tools.

   | Tool | Version | Check |
   |---|---|---|
   | kubectl | any recent | `kubectl version --client` |
   | Python | 3.11 or newer | `python3 --version` |
   | make, curl, openssl, git | any | `make --version` |

3. Keep ports 3000, 8443 and 8025 free. If Keycloak from `make up` is running, stop it with `make down`, because both use 8025. Stop a console started with `make dev` too.

4. Give Docker about 4 GB of memory for the cluster. Keycloak asks for 1 GB of it.

### Do it

1. Install it.

   ```bash
   make cluster-up
   ```

   This first creates four Secrets in the cluster, from new random values: Keycloak's admin password, the database password, a certificate, and the key that seals the console's session cookie. They are never in Git. Then it hands the rest to Argo CD and waits. The first start takes a few minutes, because the images are downloaded and Keycloak creates its database tables.

2. Create your users, from the same file as on the laptop.

   ```bash
   make cluster-users
   ```

3. Open it. This keeps the console, Keycloak and the mail catcher reachable until you press Ctrl-C.

   ```bash
   make cluster-open
   ```

   - http://localhost:8025 shows the invite emails. Open yours and choose a password. Your browser warns about the certificate on the way, because it comes from the local certificate authority made in step 1. Accept it.
   - http://localhost:3000 is the console. Press Sign in, type your password on Keycloak's page, and you land on Overview.
   - https://localhost:8443/admin is Keycloak's own admin screen. Its user is `admin`. Print its password with:

     ```bash
     kubectl -n identity get secret keycloak-admin -o jsonpath='{.data.password}' | base64 -d
     ```

### After

1. Change it through Git. Edit a file under `identity/k8s/`, `console/k8s/` or `clusters/kind/`, and merge it to `main`. Argo CD applies it within about three minutes. A change made by hand on the cluster is undone the same way.

2. Know what survives. Users and settings live in PostgreSQL, on a disk of its own. Restarting the pods, or running `make cluster-up` again, keeps them. `make cluster-down` deletes them.

3. Move to a new console. aegis-web publishes an image each time the `version` in its `package.json` rises. Put the new version in `console/k8s/console.yaml` and `clusters/kind/console/kustomization.yaml`, and merge. `make lint` fails when the two differ.

4. Renew the certificate once a year. It is valid for 397 days.

   ```bash
   kubectl -n identity delete secret keycloak-tls
   make cluster-up
   kubectl -n identity rollout restart deployment/keycloak
   kubectl -n console rollout restart deployment/console
   ```

5. See what is going on.

   ```bash
   make cluster-status
   ```

6. Remove it, with every user and setting.

   ```bash
   make cluster-down
   ```

### If something goes wrong

| What you see | Why | Fix |
|---|---|---|
| `make cluster-up` stops with `Argo CD says: ...` | A pod could not start in ten minutes, or an image is still downloading | `make cluster-status` shows the pods, the events and Keycloak's log. Then `make cluster-up` again |
| `no matches for kind "Application"` | The cluster has no Argo CD | Finish the aegis-infra runbook first |
| A pod stays `Pending` | The cluster has no room, or no default storage | `kubectl -n identity describe pod <name>` says which |
| The console pod shows `ErrImagePull` or `ImagePullBackOff` | That version of the console image is not published, or the package on ghcr.io is still private | On GitHub open aegis-web, Packages, `aegis-web`, Package settings, and change the visibility to public. Check that the `publish` workflow ran |
| After Sign in, the browser cannot open `localhost:8443` | `make cluster-open` is not running | Run it, and keep it open |
| The console says "The sign-in service did not answer" | Keycloak is not ready, or its certificate was renewed and the console still trusts the old one | `make cluster-status`. After a renewal, restart the console as in step 4 above |
| `Keycloak on https://localhost:8443 or the console on http://localhost:3000 did not answer` | One of the ports is in use on your machine, or a pod is not running | Free the port. Then `make cluster-status` |
| `certificate verify failed` from the users script | It was run without the wrapper that trusts the local certificate | Use `make cluster-users` |
| Keycloak's log says `password authentication failed` | The database Secret was deleted while the disk was kept | `make cluster-down`, then `make cluster-up` and `make cluster-users` |
| A change to `identity/realm.json` does nothing | The realm file is read only when the realm is first created | Change it in the admin screen, or start again with `make cluster-down` |
| All users are gone | `make cluster-down` deletes the database disk | `make cluster-up` and `make cluster-users` |

## Runbook: the agent services on the cluster

`make cluster-up` also installs what stands behind "ask a question":

```text
  namespace "agents"
    agents         takes a question, asks the model, uses the tools, waits for an admin before any change
    iris           the model router. Paid models are off
    clio           the flight recorder, with its own PostgreSQL
    tools-read     looks at the cluster. Its Kubernetes account can only read, and only in "demo"
    tools-change   restarts a deployment in "demo", only with an admin's signed approval
    stand-in-model a few fixed rules in place of a model, so this works with nothing downloaded
  namespace "demo"
    hello          one tiny deployment for the agents to look at and restart
```

**The model here is a stand-in, not a model.** It follows three fixed rules, which is enough to see a question travel
through sign-in, the policy, the tools and the record. It costs nothing. A real local model comes in at step 4.

### Before you start

- The cluster runbook above is done, or you are about to run it: this is the same `make cluster-up`.
- Nothing else. The four images are public on ghcr.io and the cluster pulls them itself.

### Do it

1. Install it. On a cluster you installed earlier this adds the agent services and keeps your users.

   ```bash
   make cluster-up
   ```

   Besides the Secrets from before, this makes the flight recorder's database password and the key pair behind
   every approval. The private half goes to the agent service only, the public half to the change tool only.
   It also gives the agent service its own sign-in at Keycloak. Keycloak makes that secret; it is never in Git.

2. Ask something.

   ```bash
   make cluster-ask Q="What is running in the demo namespace?"
   ```

   You see every step as the flight recorder has it: `asked`, `model`, `tool_call`, `verdict`, `tool_result`, `answer`.

3. Ask for a change.

   ```bash
   make cluster-ask Q="Please restart hello in demo"
   ```

   The run stops at `approval_wanted`. Nothing is restarted: a change needs a person in the admin group, and this
   command signs in as the agent service, which is not a person. Approving is done in the console.

4. Do the same in the console. With `make cluster-open` running, open <http://localhost:3000/ask> and sign in.
   Type a question and you land on the run's page, which shows each step as it happens. Ask for the restart, then
   sign in as an admin, open that run and press **Approve**. A reader sees the request but gets no button.
   The card says how risky the change is, for example "Medium risk, 45 of 100", with the reasons under it. `hello` runs
   as one copy, so "only one copy runs" is always one of them.

5. Later, use a real model. In `clusters/kind/agents/kustomization.yaml` change `IRIS_LOCAL_URL` and `IRIS_LOCAL_MODEL`
   to a model the cluster can reach, on a branch, and install that branch with `make cluster-up REVISION=<branch>`.

### After

- `kubectl -n agents get pods` shows seven pods running.
- `make cluster-e2e` signs in as a reader and an admin, asks, has the reader refused on approving, approves as the
  admin, and checks with Kubernetes that `hello` was really restarted.
  It does this twice: once straight at the agent service, and once through the console's Ask page.
- What the agents may do is in `clusters/kind/agents/policy.yaml`: read in `demo`, restart in `demo`, nothing else.
  Change it through Git, like everything here. Check it first with `aegis-guard validate`.
- To move a service to a new version, put the version in `agents/k8s/` (and in `clusters/kind/agents/` and `tests/`
  where the same image is named), and merge. `make lint` fails when two places name different versions.

### If something goes wrong

| What you see | Why | Fix |
|---|---|---|
| A pod in `agents` shows `ErrImagePull` | That version of the image is not published, or its package on ghcr.io is private | Publish it by merging to `main` in its repository. If it is private: the repository, Packages, the package, Package settings, make it public |
| `agents`, `iris` or `clio` restarts with `invalid literal for int() ... 'tcp://10.96...'` | Kubernetes gave the pod a variable named after a Service (`AGENTS_PORT=tcp://...`), and the service read it as its port number | Keep `enableServiceLinks: false` in the pod, as the manifests here have it |
| The `agents` pod stays `ContainerCreating` | It waits for its sign-in Secret, which is made after Keycloak is up | `make cluster-agent-client` |
| `make cluster-ask` says the agent services are not running yet | The `agents` or `clio` pod is not ready | `make cluster-status` shows the pods and their logs |
| A run ends with `sign-in: the identity provider refused the agent service` | Keycloak was reinstalled and made a new secret | `make cluster-agent-client`, then `kubectl -n agents rollout restart deployment/agents` |
| Every call between services is refused with 401 | The services cannot fetch Keycloak's keys, usually after the certificate was renewed | `make cluster-up` copies the new certificate. Then restart the deployments in `agents` |
| The console's Ask page says the agents cannot be reached | `AGENTS_URL` or `CLIO_URL` is missing from the console's settings, or the `agents` or `clio` pod is not ready | `kubectl -n console get configmap -o yaml` shows the two addresses. `make cluster-status` shows the pods |
| A `verdict` step says `refused` | The policy does not allow that tool or that namespace | That is the policy working. Change `policy.yaml` if it should be allowed |
| A `tool_result` says `Kubernetes answered 403` | The tool's Kubernetes account lacks that right | Add it in `clusters/kind/agents/access.yaml`, as narrowly as the policy |

## What the realm sets up

`identity/realm.json` is the whole configuration. It is loaded when Keycloak first starts.

- Sign-in with an email address. People cannot register themselves.
- Passwords of at least 12 characters, and a lockout after repeated wrong ones.
- Sign-ins and admin actions are recorded. Sign-in records are kept for 30 days.
- A sign-in client for the console, `aegis-web`, which uses the browser flow with PKCE and no stored secret. Its tokens carry the four user-management roles and nothing else.
- Organizations are switched on, ready for one organization per tenant.

## Where things are

```text
identity/realm.json          the realm: groups, password rules, the console's sign-in client
identity/compose.yaml        Keycloak and the mail catcher for your machine
identity/add_users.py        the users script. Python only, nothing to install
identity/users.example.csv   the file format
identity/.env.example        the settings for real email
identity/k8s/                Keycloak for a cluster: what is the same on every cluster
identity/kustomization.yaml  puts identity/k8s/ and the realm file together
clusters/kind/identity/      what a kind cluster adds: its address and the mail catcher
console/k8s/                 the console for a cluster: what is the same on every cluster
clusters/kind/console/       what a kind cluster adds: the addresses, and a helper to reach Keycloak
argocd/                      tells Argo CD which folders to keep the cluster equal to
scripts/cluster-secrets.sh   makes the Secrets that are never in Git
scripts/make-tls.sh          makes the local certificate
scripts/with-cluster.sh      runs a command with the console and Keycloak on the cluster reachable
tests/test_add_users.py      tests that need no Keycloak
tests/e2e.py                 the same script against a real Keycloak
tests/intruder.yaml          a pod that must not reach the database, for the network policy check
agents/k8s/                  the agent services for a cluster: what is the same on every cluster
clusters/kind/agents/        what a kind cluster adds: addresses, the policy, Kubernetes rights, the stand-in model, the demo
identity/agent_client.py     gives the agent service its sign-in at Keycloak and stores it in the cluster, also on a Keycloak installed earlier
scripts/ask.py               asks the agents a question from a terminal
tests/intruder-agents.yaml   a pod that must not reach the tools that make changes
Makefile                     every command
```

## Check your changes

```bash
make install   # installs ruff, by exact version and checksum
make check     # lint, and the tests that need no Keycloak. Needs kubectl, to build the cluster files
make up && make e2e                   # the script against the real Keycloak on your machine
make cluster-up && make cluster-e2e   # the same against a cluster, a sign-in at the console, a restart, and a check that nothing was lost
```

CI runs all of them on every pull request, the last one on a kind cluster it creates with aegis-infra. The end-to-end checks use `example.com` addresses and the mail catcher, and they need an empty realm.

## Not here yet

- Clusters other than kind. A real cluster needs its own folder under `clusters/`, with a real address, a real certificate, a way in from outside and a real mail server.
- PostgreSQL with failover and backups. There is one database pod and nothing copies its disk.
- More than one Keycloak pod. The files allow it, and it has not been tried.
- A way in without a port-forward. A real cluster needs a gateway, and real names and certificates for the console and Keycloak.
- Tenants. Organizations are switched on in the realm, but nothing creates them yet.
- A real model on the cluster. The stand-in follows fixed rules. Pointing iris at a real model is a setting; running one inside the cluster is not set up.
- Encryption between the agent services. They talk plain HTTP inside their namespace, behind network policies.
- Okta or Microsoft Entra in place of Keycloak. Sign-in will work by changing settings. The users script talks to Keycloak's own admin API and would need its own version for each.

See [SECURITY.md](SECURITY.md) for what is enforced.
