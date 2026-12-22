# Changelog

## Unreleased

- The agent services on the cluster, installed by Argo CD from `clusters/kind/agents`: the agent service, the model
  router, the flight recorder with its database, the tools as a read copy and a change copy, and a stand-in model.
- The realm gives tokens the audience `aegis-api` and has a client for the agent service, with no secret in Git.
  `identity/agent_client.py` adds both to a Keycloak installed earlier.
- `make cluster-ask` asks a question from a terminal. `make cluster-e2e` now also asks as a reader, approves a restart
  as an admin and checks with Kubernetes that it happened.

- The console on the cluster is aegis-web 0.2.0 and knows where the agent service and the flight recorder are, so
  people ask and approve on its Ask page. `make cluster-e2e` asks and approves through the console as well.
- Every pod in `agents` has `enableServiceLinks: false`. Without it Kubernetes hands `AGENTS_PORT=tcp://...` to
  services that read that name as a port number.

- The agent service is 0.2.0 and the console 0.3.0: a change that waits for approval now comes with a risk level, a
  score and the reasons, worked out by janus-change-risk from facts the agent service looks up on the cluster.
  `make cluster-e2e` checks them at the agent service and on the console's approval card.

## 0.1.0 (not tagged yet)

- The `aegis` realm with `admin` and `read` groups and the console's sign-in client
- Keycloak and a mail catcher for your own machine, started with `make up`
- `identity/add_users.py`: create users from a CSV file, each in its group, with an invite email
- Fixed: the link in an invite now goes straight to choosing a password. Before, Keycloak stopped the person after the click and sent a second email asking them to verify their address.
- Fixed: Keycloak's admin API now accepts the console's tokens. Keycloak 26.8 checks for the `kc-admin-api` scope, and the console's client did not have it.
- The console's client no longer has "full scope". Its tokens carry the four user-management roles and nothing else the person may hold.
- Keycloak on a cluster through Argo CD: production mode, https only, PostgreSQL on its own disk. Set up for kind, with `make cluster-up`, `cluster-users`, `cluster-open`, `cluster-status` and `cluster-down`
- Pods run as a normal user with a read-only file system under the restricted pod security standard, and network policies let only Keycloak reach the database
- CI installs it on a kind cluster, runs the end-to-end checks, restarts the database and Keycloak, and checks that nothing was lost
- The console on the cluster, next to Keycloak: `make cluster-up` installs both, and `make cluster-open` opens the console on http://localhost:3000
- CI signs in at the console on the kind cluster as an admin and as a reader
