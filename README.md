# aegis-deploy

What runs on the Aegis clusters, and how it is set up. Argo CD installs things from this repository.

The first piece is sign-in: Keycloak with two groups, `admin` and `read`, a screen to manage users, and a script that creates users from a file. There are two ways to run it, and both cost nothing.

| Where | How | For |
|---|---|---|
| Your laptop | Docker, `make up` | Trying things out, and building the console against it |
| A cluster | Argo CD, `make cluster-up` | Production mode: https only, PostgreSQL, data that survives restarts. Tested on a kind cluster |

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

## Runbook: Keycloak on a cluster, through Argo CD

```text
  make cluster-up  -->  Argo CD  --reads this repository-->  namespace "identity"
                                                               Keycloak     https only, production mode
                                                               PostgreSQL   its own disk
                                                               mail catcher on kind only
```

What is here is set up for a kind cluster, the free one on your own machine. Keycloak answers on https://localhost:8443 through a port-forward. Other clusters need their own folder under `clusters/`, and that is not here yet.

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

3. Keep ports 8443 and 8025 free. If Keycloak from `make up` is running, stop it with `make down`, because both use 8025.

4. Give Docker about 4 GB of memory for the cluster. Keycloak asks for 1 GB of it.

### Do it

1. Install it.

   ```bash
   make cluster-up
   ```

   This first creates three Secrets in the cluster, from new random values: the admin password, the database password and a certificate. They are never in Git. Then it hands the rest to Argo CD and waits. The first start takes a few minutes, because the images are downloaded and Keycloak creates its database tables.

2. Create your users, from the same file as on the laptop.

   ```bash
   make cluster-users
   ```

3. Open it. This keeps Keycloak and the mail catcher reachable until you press Ctrl-C.

   ```bash
   make cluster-open
   ```

   - https://localhost:8443/admin is the admin screen. Your browser warns about the certificate, because it comes from the local certificate authority made in step 1. Accept it.
   - http://localhost:8025 shows the invite emails.
   - The admin user is `admin`. Print its password with:

     ```bash
     kubectl -n identity get secret keycloak-admin -o jsonpath='{.data.password}' | base64 -d
     ```

### After

1. Change it through Git. Edit a file under `identity/k8s/` or `clusters/kind/identity/`, and merge it to `main`. Argo CD applies it within about three minutes. A change made by hand on the cluster is undone the same way.

2. Know what survives. Users and settings live in PostgreSQL, on a disk of its own. Restarting the pods, or running `make cluster-up` again, keeps them. `make cluster-down` deletes them.

3. Use the console with it. In [aegis-web](https://github.com/debanjan0212/aegis-web), with `make cluster-open` running in another terminal:

   ```bash
   kubectl -n identity get secret keycloak-tls -o jsonpath='{.data.ca\.crt}' | base64 -d > /tmp/aegis-local-ca.crt
   OIDC_ISSUER=https://localhost:8443/realms/aegis NODE_EXTRA_CA_CERTS=/tmp/aegis-local-ca.crt make dev
   ```

4. Renew the certificate once a year. It is valid for 397 days.

   ```bash
   kubectl -n identity delete secret keycloak-tls
   make cluster-up
   kubectl -n identity rollout restart deployment/keycloak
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
| `Keycloak did not answer on https://localhost:8443` | Port 8443 is in use on your machine, or the pod is not running | Free the port. Then `make cluster-status` |
| `certificate verify failed` from the users script | It was run without the wrapper that trusts the local certificate | Use `make cluster-users` |
| Keycloak's log says `password authentication failed` | The database Secret was deleted while the disk was kept | `make cluster-down`, then `make cluster-up` and `make cluster-users` |
| A change to `identity/realm.json` does nothing | The realm file is read only when the realm is first created | Change it in the admin screen, or start again with `make cluster-down` |
| All users are gone | `make cluster-down` deletes the database disk | `make cluster-up` and `make cluster-users` |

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
argocd/identity.yaml         tells Argo CD which folder to keep the cluster equal to
scripts/cluster-secrets.sh   makes the three Secrets that are never in Git
scripts/make-tls.sh          makes the local certificate
scripts/with-cluster.sh      runs a command with the cluster's Keycloak reachable and trusted
tests/test_add_users.py      tests that need no Keycloak
tests/e2e.py                 the same script against a real Keycloak
tests/intruder.yaml          a pod that must not reach the database, for the network policy check
Makefile                     every command
```

## Check your changes

```bash
make install   # installs ruff, by exact version and checksum
make check     # lint, and the tests that need no Keycloak. Needs kubectl, to build the cluster files
make up && make e2e                   # the script against the real Keycloak on your machine
make cluster-up && make cluster-e2e   # the same against a cluster, then a restart, then a check that nothing was lost
```

CI runs all of them on every pull request, the last one on a kind cluster it creates with aegis-infra. The end-to-end checks use `example.com` addresses and the mail catcher, and they need an empty realm.

## Not here yet

- Clusters other than kind. A real cluster needs its own folder under `clusters/`, with a real address, a real certificate, a way in from outside and a real mail server.
- PostgreSQL with failover and backups. There is one database pod and nothing copies its disk.
- More than one Keycloak pod. The files allow it, and it has not been tried.
- The console on the cluster. It still runs on your machine.
- Tenants. Organizations are switched on in the realm, but nothing creates them yet.
- Okta or Microsoft Entra in place of Keycloak. Sign-in will work by changing settings. The users script talks to Keycloak's own admin API and would need its own version for each.

See [SECURITY.md](SECURITY.md) for what is enforced.
