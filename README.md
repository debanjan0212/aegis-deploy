# aegis-deploy

What runs on the Aegis clusters, and how it is set up. Argo CD will install things from this repository.

The first piece is here now: sign-in. It gives you Keycloak on your own machine with two groups, `admin` and `read`, a screen to manage users, and a script that creates users from a file.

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
tests/test_add_users.py      tests that need no Keycloak
tests/e2e.py                 the same script against a real Keycloak
Makefile                     every command
```

## Check your changes

```bash
make install   # installs ruff, by exact version and checksum
make check     # lint, and the tests that need no Keycloak
make up && make e2e   # the script against the real Keycloak on your machine
```

CI runs all three on every pull request. `make e2e` uses `example.com` addresses and the mail catcher.

## Not here yet

- Keycloak on a cluster, in production mode with Postgres and TLS, installed by Argo CD. What is here is for your own machine: plain HTTP and a file database.
- Tenants. Organizations are switched on in the realm, but nothing creates them yet.
- Okta or Microsoft Entra in place of Keycloak. Sign-in will work by changing settings. The users script talks to Keycloak's own admin API and would need its own version for each.

See [SECURITY.md](SECURITY.md) for what is enforced.
