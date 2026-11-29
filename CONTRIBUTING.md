# Contributing

1. Start a branch from `main`: `feature/<name>` for new work, `fix/<name>` for a fix.
2. Run `make check` before every push. Run `make up && make e2e` when you touched `identity/`. Run `make cluster-up && make cluster-e2e` on a kind cluster when you touched `identity/k8s/`, `console/`, `clusters/`, `argocd/` or `scripts/`.
3. Open a pull request into `main`. Nobody pushes straight to `main`.
4. `ci` and `security` must be green before the merge.

Rules for a change here:

- No password, token or real email address in any file. Tests use `example.com` addresses and values made at run time.
- A change to `identity/realm.json` comes with a check in `tests/e2e.py` that proves it against a real Keycloak.
- A new decision in `identity/add_users.py` comes with a test in `tests/test_add_users.py`.
- The script stays plain Python with nothing to install, so anyone can run it.
- Every pod keeps a read-only file system and passes the `restricted` pod security standard. A Secret is made by `scripts/cluster-secrets.sh` and never written to a file in Git.
- The same image has the same version in `identity/compose.yaml`, `identity/k8s/`, `console/`, `clusters/` and `tests/`. `make lint` checks this.
