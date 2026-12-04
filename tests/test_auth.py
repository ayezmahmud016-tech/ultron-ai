import tempfile, unittest, os
from ultron_core.auth import AuthenticationError, OwnerAuthService

class OwnerAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "auth.sqlite3")
        self.auth = OwnerAuthService(self.path, b"s" * 48, access_ttl_seconds=120)
        self.auth.bootstrap_owner("owner1", "a-very-long-test-password")

    def tearDown(self):
        self.tmp.cleanup()

    def test_login_and_access_validation(self):
        result = self.auth.login("owner1", "a-very-long-test-password")
        owner = self.auth.verify_access(result["access_token"])
        self.assertEqual(owner["username"], "owner1")

    def test_wrong_password_rejected(self):
        with self.assertRaises(AuthenticationError):
            self.auth.login("owner1", "wrong-password")

    def test_refresh_rotates_and_old_token_cannot_be_reused(self):
        first = self.auth.login("owner1", "a-very-long-test-password")
        second = self.auth.refresh(first["refresh_token"])
        self.auth.verify_access(second["access_token"])
        with self.assertRaises(AuthenticationError):
            self.auth.refresh(first["refresh_token"])

    def test_logout_revokes_refresh_token(self):
        result = self.auth.login("owner1", "a-very-long-test-password")
        self.auth.logout(result["refresh_token"])
        with self.assertRaises(AuthenticationError):
            self.auth.refresh(result["refresh_token"])

    def test_single_owner_id_is_available_for_database_partition(self):
        self.assertTrue(self.auth.get_single_owner_id())

    def test_single_owner_id_rejects_multiple_active_owners(self):
        with self.auth._db() as db:
            db.execute("INSERT INTO owners(owner_id,username,salt,password_hash,created_at) VALUES(?,?,?,?,?)",
                       ("second-owner", "owner2", b"x" * 16, b"y" * 64, 2))
        with self.assertRaises(RuntimeError):
            self.auth.get_single_owner_id()

    def test_bootstrap_is_one_time(self):
        with self.assertRaises(RuntimeError):
            self.auth.bootstrap_owner("owner2", "another-long-password")

if __name__ == '__main__':
    unittest.main()
