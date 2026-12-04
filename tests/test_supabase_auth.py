import json
import unittest
from uuid import uuid4

import httpx

from ultron_core.supabase_auth import SupabaseAuthVerifier, SupabaseAuthenticationError


class SupabaseAuthVerifierTests(unittest.TestCase):
    def setUp(self):
        self.subject = str(uuid4())
        self.user = {"id": self.subject, "email": "owner@example.com",
                     "user_metadata": {"role": "admin"}}

    def verifier(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return SupabaseAuthVerifier(
            "https://wllqetfniynsqwvbvffj.supabase.co",
            "sb_publishable_test_key_12345",
            self.subject,
            "ultron-owner",
            client=client,
        ), client

    def test_accepts_supabase_user_endpoint_and_returns_configured_owner(self):
        def handler(request):
            self.assertEqual(request.url.path, "/auth/v1/user")
            self.assertEqual(request.headers["apikey"], "sb_publishable_test_key_12345")
            self.assertEqual(request.headers["authorization"], "Bearer valid-session-token-123456")
            return httpx.Response(200, json=self.user)
        verifier, client = self.verifier(handler)
        try:
            result = verifier.verify_access("valid-session-token-123456")
            self.assertEqual(result, {"owner_id": "ultron-owner", "username": "owner@example.com"})
        finally:
            client.close()

    def test_rejects_non_owner_even_if_user_metadata_claims_admin(self):
        self.user["id"] = str(uuid4())
        verifier, client = self.verifier(lambda request: httpx.Response(200, json=self.user))
        try:
            with self.assertRaises(SupabaseAuthenticationError):
                verifier.verify_access("valid-session-token-123456")
        finally:
            client.close()

    def test_rejects_invalid_or_expired_session(self):
        verifier, client = self.verifier(lambda request: httpx.Response(401, json={"message": "invalid"}))
        try:
            with self.assertRaises(SupabaseAuthenticationError):
                verifier.verify_access("valid-session-token-123456")
        finally:
            client.close()

    def test_rejects_malformed_user_response(self):
        verifier, client = self.verifier(lambda request: httpx.Response(200, json={"id": "not-a-uuid"}))
        try:
            with self.assertRaises(SupabaseAuthenticationError):
                verifier.verify_access("valid-session-token-123456")
        finally:
            client.close()

    def test_rejects_invalid_configuration(self):
        with self.assertRaises(ValueError):
            SupabaseAuthVerifier("http://insecure.example", "publishable-key-long-enough",
                                 self.subject, "owner")
        with self.assertRaises(ValueError):
            SupabaseAuthVerifier("https://example.supabase.co", "publishable-key-long-enough",
                                 "not-a-uuid", "owner")

    def test_rejects_short_tokens_without_network_call(self):
        verifier, client = self.verifier(lambda request: self.fail("network must not be called"))
        try:
            with self.assertRaises(SupabaseAuthenticationError):
                verifier.verify_access("short")
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
