"""Tests that need no Keycloak: reading the file, the URL check, and the decisions sync makes."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "identity"))

import add_users  # noqa: E402
from add_users import User  # noqa: E402

HEADER = "email,first_name,last_name,group\n"


def file_with(text: str, encoding: str = "utf-8") -> str:
    handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding=encoding, newline="")
    handle.write(text)
    handle.close()
    return handle.name


class ReadUsers(unittest.TestCase):
    def test_reads_a_good_file(self):
        users = add_users.read_users(file_with(HEADER + "Asha@Example.com, Asha ,Rao,admin\nravi@example.com,Ravi,Kumar,read\n"))
        self.assertEqual(users, [User("asha@example.com", "Asha", "Rao", "admin"), User("ravi@example.com", "Ravi", "Kumar", "read")])

    def test_reads_a_file_saved_from_excel(self):
        path = file_with(HEADER.replace("\n", "\r\n") + "asha@example.com,Asha,Rao,admin\r\n", encoding="utf-8-sig")
        self.assertEqual(len(add_users.read_users(path)), 1)

    def test_reports_every_problem_in_one_go(self):
        rows = "not-an-email,A,B,admin\nasha@example.com,Asha,Rao,owner\nasha@example.com,Asha,,read\n"
        with self.assertRaises(ValueError) as caught:
            add_users.read_users(file_with(HEADER + rows))
        message = str(caught.exception)
        expected = (
            "line 2: 'not-an-email' is not an email",
            "line 3: group is 'owner'",
            "line 4: asha@example.com is in the file twice",
            "line 4: first_name and last_name",
        )
        for text in expected:
            self.assertIn(text, message)

    def test_refuses_a_wrong_first_line(self):
        with self.assertRaises(ValueError):
            add_users.read_users(file_with("email,group\nasha@example.com,admin\n"))

    def test_refuses_a_file_with_no_users(self):
        with self.assertRaises(ValueError):
            add_users.read_users(file_with(HEADER))


class CheckUrl(unittest.TestCase):
    def test_allows_https_anywhere_and_http_on_this_machine(self):
        for url in ("https://sso.example.com", "http://localhost:8080", "http://127.0.0.1:8080"):
            add_users.check_url(url)

    def test_refuses_plain_http_to_another_machine_and_other_schemes(self):
        for url in ("http://sso.example.com", "file:///etc/hostname", "ftp://localhost"):
            with self.assertRaises(ValueError):
                add_users.check_url(url)


class FakeKeycloak:
    """Stands in for Keycloak with the same methods, and remembers what was asked of it."""

    def __init__(self, mail=True, existing=None, invite_fails=False):
        self.mail = mail
        self.groups = dict(existing or {})  # email -> set of group names
        self.invite_fails = invite_fails
        self.invited, self.passwords = [], {}

    def group_ids(self):
        return {"admin": "admin", "read": "read"}

    def has_mail_server(self):
        return self.mail

    def find_user(self, email):
        return email if email in self.groups else None

    def create_user(self, user):
        self.groups[user.email] = set()
        return user.email

    def groups_of(self, user_id):
        return set(self.groups[user_id])

    def join(self, user_id, group_id):
        self.groups[user_id].add(group_id)

    def leave(self, user_id, group_id):
        self.groups[user_id].discard(group_id)

    def send_invite(self, user_id):
        if self.invite_fails:
            raise RuntimeError("mail server said no")
        self.invited.append(user_id)

    def set_temporary_password(self, user_id, password):
        self.passwords[user_id] = password


def run_sync(keycloak, users, dry_run=False):
    with contextlib.redirect_stdout(io.StringIO()) as output:
        result = add_users.sync(keycloak, users, dry_run)
    return result, output.getvalue()


ASHA = User("asha@example.com", "Asha", "Rao", "admin")


class Sync(unittest.TestCase):
    def test_a_new_user_joins_the_group_and_is_invited(self):
        keycloak = FakeKeycloak()
        (passwords, not_invited), _ = run_sync(keycloak, [ASHA])
        self.assertEqual(keycloak.groups, {ASHA.email: {"admin"}})
        self.assertEqual(keycloak.invited, [ASHA.email])
        self.assertEqual((passwords, not_invited), ({}, []))

    def test_a_second_run_changes_nothing_and_sends_no_second_email(self):
        keycloak = FakeKeycloak()
        run_sync(keycloak, [ASHA])
        _, output = run_sync(keycloak, [ASHA])
        self.assertEqual(keycloak.invited, [ASHA.email])
        self.assertIn("no change", output)

    def test_a_changed_group_moves_the_user(self):
        keycloak = FakeKeycloak(existing={ASHA.email: {"read"}})
        run_sync(keycloak, [ASHA])
        self.assertEqual(keycloak.groups[ASHA.email], {"admin"})
        self.assertEqual(keycloak.invited, [])

    def test_without_a_mail_server_a_temporary_password_is_set_and_returned(self):
        keycloak = FakeKeycloak(mail=False)
        (passwords, _), _ = run_sync(keycloak, [ASHA])
        self.assertEqual(keycloak.passwords[ASHA.email], passwords[ASHA.email])
        self.assertGreaterEqual(len(passwords[ASHA.email]), 12)

    def test_a_failed_invite_is_reported_and_the_user_is_still_in_the_group(self):
        keycloak = FakeKeycloak(invite_fails=True)
        (_, not_invited), _ = run_sync(keycloak, [ASHA])
        self.assertEqual(not_invited, [ASHA.email])
        self.assertEqual(keycloak.groups[ASHA.email], {"admin"})

    def test_a_dry_run_changes_nothing(self):
        keycloak = FakeKeycloak(existing={"ravi@example.com": {"read"}})
        _, output = run_sync(keycloak, [ASHA, User("ravi@example.com", "Ravi", "Kumar", "admin")], dry_run=True)
        self.assertEqual(keycloak.groups, {"ravi@example.com": {"read"}})
        self.assertEqual(keycloak.invited, [])
        self.assertIn("would be created in admin", output)
        self.assertIn("would be moved from read to admin", output)


if __name__ == "__main__":
    unittest.main()
