# Changelog

## 0.1.0 (not tagged yet)

- The `aegis` realm with `admin` and `read` groups and the console's sign-in client
- Keycloak and a mail catcher for your own machine, started with `make up`
- `identity/add_users.py`: create users from a CSV file, each in its group, with an invite email
- Fixed: the link in an invite now goes straight to choosing a password. Before, Keycloak stopped the person after the click and sent a second email asking them to verify their address.
- Fixed: Keycloak's admin API now accepts the console's tokens. Keycloak 26.8 checks for the `kc-admin-api` scope, and the console's client did not have it.
- The console's client no longer has "full scope". Its tokens carry the four user-management roles and nothing else the person may hold.
