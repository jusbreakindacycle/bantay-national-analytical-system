"""Unit tests for the fail-closed systemd agent-runtime preflight."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import agent_runtime_preflight as runtime  # noqa: E402


class SystemdCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="bantay-runtime-test-"))
        self.paths = {name: self.root / name for name in ("work", "home", "scratch", "other")}
        for path in self.paths.values():
            path.mkdir()

    def command(self):
        return runtime.build_systemd_command(
            unit="bantay-runtime-test",
            user="bantay-test",
            **self.paths,
            probe_script="print('fake-only')",
            child_pid_file=self.paths["scratch"] / "child.pid",
            secret_file=Path("/root/synthetic-secret"),
        )

    def test_command_uses_system_service_and_non_root_identity(self):
        argv = self.command()
        self.assertIn("--service-type=exec", argv)
        self.assertIn("--property=User=bantay-test", argv)
        self.assertIn("--property=Group=bantay-test", argv)
        self.assertIn("--property=NoNewPrivileges=yes", argv)
        self.assertIn("--property=CapabilityBoundingSet=", argv)

    def test_command_enforces_narrow_filesystem_allowlist(self):
        argv = self.command()
        rw = next(x for x in argv if x.startswith("--property=ReadWritePaths="))
        self.assertEqual(
            rw,
            "--property=ReadWritePaths=" + " ".join(
                str(self.paths[name]) for name in ("work", "home", "scratch")
            ),
        )
        self.assertIn("--property=ProtectSystem=strict", argv)
        self.assertIn("--property=ProtectHome=yes", argv)
        inaccessible = next(x for x in argv if x.startswith("--property=InaccessiblePaths="))
        self.assertIn(str(self.paths["other"]), inaccessible)
        self.assertIn("/root", inaccessible)
        self.assertIn("/home", inaccessible)

    def test_command_denies_network_and_limits_resources(self):
        argv = self.command()
        self.assertIn("--property=RestrictAddressFamilies=AF_UNIX", argv)
        self.assertIn("--property=IPAddressDeny=any", argv)
        self.assertIn("--property=MemoryMax=1G", argv)
        self.assertIn("--property=CPUQuota=200%", argv)
        self.assertIn("--property=TasksMax=64", argv)
        self.assertIn("--property=RuntimeMaxSec=45s", argv)
        self.assertIn("--property=KillMode=control-group", argv)

    def test_command_does_not_forward_host_or_model_credentials(self):
        argv = self.command()
        self.assertIn("--property=UnsetEnvironment=GITHUB_TOKEN GH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN", argv)
        self.assertFalse(any("GITHUB_TOKEN=" in x for x in argv))
        self.assertFalse(any("ANTHROPIC_API_KEY=" in x for x in argv))

    def test_relative_and_whitespace_paths_are_rejected(self):
        with self.assertRaises(runtime.PreflightError):
            runtime._systemd_properties("bantay-test", Path("relative"), self.paths["home"],
                                         self.paths["scratch"], self.paths["other"])
        with self.assertRaises(runtime.PreflightError):
            runtime._systemd_properties("bantay-test", self.paths["work"],
                                         self.root / "home with space", self.paths["scratch"],
                                         self.paths["other"])

    def test_probe_is_not_a_real_agent_invocation(self):
        self.assertNotIn("claude", runtime._PROBE_SCRIPT.lower())
        self.assertIn("socket.AF_INET", runtime._PROBE_SCRIPT)
        self.assertIn("except OSError:\\n    sock = None", runtime._PROBE_SCRIPT)
        self.assertIn("other-task-secret.txt", runtime._PROBE_SCRIPT)
        self.assertIn("time.sleep(120)", runtime._PROBE_SCRIPT)


if __name__ == "__main__":
    unittest.main()
