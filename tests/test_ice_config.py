import unittest

from ultron_core.ice_config import build_ice_server_config


class IceConfigTests(unittest.TestCase):
    def test_defaults_to_public_stun_without_turn_secret(self):
        result = build_ice_server_config("owner-1", environ={}, now=1000)
        self.assertFalse(result["turn_configured"])
        self.assertEqual(result["ice_servers"][0]["urls"], ["stun:stun.l.google.com:19302"])

    def test_generates_short_lived_coturn_rest_credentials(self):
        env = {
            "ULTRON_TURN_URLS": "turn:turn.example.test:3478?transport=udp,turns:turn.example.test:5349",
            "ULTRON_TURN_SHARED_SECRET": "x" * 48,
            "ULTRON_TURN_CREDENTIAL_TTL_SECONDS": "300",
        }
        result = build_ice_server_config("owner-1", environ=env, now=1000)
        turn = result["ice_servers"][1]
        self.assertEqual(result["expires_at"], 1300)
        self.assertEqual(turn["username"], "1300:" + turn["username"].split(":", 1)[1])
        self.assertEqual(len(turn["credential"]), 28)
        self.assertNotIn("x" * 20, str(result))

    def test_owner_identity_changes_username(self):
        env = {"ULTRON_TURN_URLS": "turn:turn.example.test:3478",
               "ULTRON_TURN_SHARED_SECRET": "x" * 48}
        first = build_ice_server_config("owner-a", environ=env, now=100)
        second = build_ice_server_config("owner-b", environ=env, now=100)
        self.assertNotEqual(first["ice_servers"][1]["username"], second["ice_servers"][1]["username"])

    def test_partial_or_invalid_configuration_fails_closed(self):
        with self.assertRaises(ValueError):
            build_ice_server_config("owner", environ={"ULTRON_TURN_URLS": "turn:turn.example.test"})
        with self.assertRaises(ValueError):
            build_ice_server_config("owner", environ={
                "ULTRON_TURN_URLS": "https://turn.example.test",
                "ULTRON_TURN_SHARED_SECRET": "x" * 48,
            })

    def test_rejects_invalid_ttl_and_owner(self):
        with self.assertRaises(ValueError):
            build_ice_server_config("owner", environ={
                "ULTRON_TURN_URLS": "turn:turn.example.test",
                "ULTRON_TURN_SHARED_SECRET": "x" * 48,
                "ULTRON_TURN_CREDENTIAL_TTL_SECONDS": "30",
            })
        with self.assertRaises(ValueError):
            build_ice_server_config("", environ={})


if __name__ == "__main__":
    unittest.main()
