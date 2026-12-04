import hashlib
from pathlib import Path
import unittest
import tempfile

from ultron_core.verified_adapters import (
    AdapterIntegrityError,
    VerifiedAdapterCatalog,
)


FIXTURE = Path(__file__).with_name("process_fixture.py")
FACTORY = "tests.process_fixture:EchoAdapter"


class VerifiedAdapterCatalogTests(unittest.TestCase):
    def _catalog(self, digest=None, root=None):
        digest = digest or hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
        return VerifiedAdapterCatalog(
            {"echo": {"factory": FACTORY, "sha256": digest}},
            trusted_roots=(root or Path(__file__).parent,),
        )

    def test_verified_factory_creates_process_adapter(self):
        adapter = self._catalog().create_process_adapter("echo")
        self.assertTrue(adapter.run({"ok": True})["success"])

    def test_modified_source_is_rejected(self):
        catalog = self._catalog(digest="0" * 64)
        with self.assertRaisesRegex(AdapterIntegrityError, "hash"):
            catalog.verify("echo")

    def test_unknown_key_is_rejected(self):
        with self.assertRaisesRegex(AdapterIntegrityError, "manifest"):
            self._catalog().verify("missing")

    def test_source_outside_trusted_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_root:
            catalog = self._catalog(root=Path(temporary_root))
            with self.assertRaisesRegex(AdapterIntegrityError, "outside trusted roots"):
                catalog.verify("echo")


if __name__ == "__main__":
    unittest.main()
