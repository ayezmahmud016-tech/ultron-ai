import json
import unittest
from types import SimpleNamespace

from ultron_core.container_preflight import (
    ContainerPreflightError, inspect_container_credential_host,
    require_container_credential_host,
)


class ContainerPreflightTests(unittest.TestCase):
    def info(self, **overrides):
        value = {
            "CgroupDriver": "systemd",
            "CgroupVersion": "2",
            "SecurityOptions": ["name=seccomp,profile=builtin", "name=cgroupns"],
        }
        value.update(overrides)
        return SimpleNamespace(returncode=0, stdout=json.dumps(value), stderr="")

    def runner(self, result=None, error=None):
        def call(*args, **kwargs):
            if error:
                raise error
            return result or self.info()
        return call

    def test_supported_linux_host_passes(self):
        report = inspect_container_credential_host(
            platform_name="linux", runner=self.runner())
        self.assertTrue(report.supported)
        self.assertIn("pidfd", report.checks)
        self.assertEqual(report.cgroup_driver, "systemd")
        self.assertEqual(report.cgroup_version, "2")

    def test_non_linux_host_fails_closed(self):
        report = inspect_container_credential_host(
            platform_name="win32", runner=self.runner())
        self.assertFalse(report.supported)
        self.assertIn("linux_required", report.failures)

    def test_rootless_docker_is_rejected(self):
        report = inspect_container_credential_host(
            platform_name="linux",
            runner=self.runner(self.info(SecurityOptions=["name=rootless"])))
        self.assertFalse(report.supported)
        self.assertIn("rootless_docker_unsupported", report.failures)

    def test_user_namespace_remapping_is_rejected(self):
        report = inspect_container_credential_host(
            platform_name="linux",
            runner=self.runner(self.info(SecurityOptions=["name=userns"])))
        self.assertFalse(report.supported)
        self.assertIn("user_namespace_remapping_unsupported", report.failures)

    def test_unsupported_cgroup_driver_and_version_are_rejected(self):
        report = inspect_container_credential_host(
            platform_name="linux",
            runner=self.runner(self.info(CgroupDriver="other", CgroupVersion="3")))
        self.assertFalse(report.supported)
        self.assertIn("unsupported_cgroup_driver", report.failures)
        self.assertIn("unsupported_cgroup_version", report.failures)

    def test_docker_info_failure_is_generic(self):
        report = inspect_container_credential_host(
            platform_name="linux", runner=self.runner(error=OSError("sensitive path")))
        self.assertFalse(report.supported)
        self.assertEqual(report.failures, ("docker_info_unavailable",))

    def test_require_raises_on_unsupported_host(self):
        with self.assertRaises(ContainerPreflightError):
            require_container_credential_host(
                platform_name="win32", runner=self.runner())


if __name__ == "__main__":
    unittest.main()
