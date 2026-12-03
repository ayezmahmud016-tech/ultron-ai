import unittest
from ultron_core.approval_tokens import ApprovalTokenError, ApprovalTokenSigner

class ApprovalTokenTests(unittest.TestCase):
    def setUp(self):
        self.signer = ApprovalTokenSigner(b"x" * 32)

    def test_valid_token_round_trip(self):
        token = self.signer.issue(task_id="t1", approval_id="a1",
            approved=True, subject="owner-1", now_epoch=100, ttl_seconds=60)
        claims = self.signer.verify(token, now_epoch=120)
        self.assertEqual(claims.task_id, "t1")
        self.assertEqual(claims.subject, "owner-1")
        self.assertTrue(claims.approved)

    def test_expired_token_is_rejected(self):
        token = self.signer.issue(task_id="t1", approval_id="a1",
            approved=True, subject="owner-1", now_epoch=100, ttl_seconds=10)
        with self.assertRaises(ApprovalTokenError):
            self.signer.verify(token, now_epoch=111)

    def test_tampered_token_is_rejected(self):
        token = self.signer.issue(task_id="t1", approval_id="a1",
            approved=True, subject="owner-1", now_epoch=100)
        encoded, signature = token.split(".", 1)
        changed = ("A" if signature[0] != "A" else "B") + signature[1:]
        with self.assertRaises(ApprovalTokenError):
            self.signer.verify(encoded + "." + changed, now_epoch=101)

    def test_short_secret_is_rejected(self):
        with self.assertRaises(ValueError):
            ApprovalTokenSigner(b"short")

if __name__ == "__main__":
    unittest.main()
