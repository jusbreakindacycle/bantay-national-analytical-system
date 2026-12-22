"""Unit tests for the fake-only private agent network namespace preflight."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import agent_runtime_network as network  # noqa: E402


class NetworkPolicyTests(unittest.TestCase):
    def test_agent_probe_uses_a_synthetic_tls_clienthello(self):
        source = network._network_probe_script()
        self.assertIn("ssl.MemoryBIO", source)
        self.assertIn('client_hello("api.anthropic.com")', source)
        self.assertIn("BANTAY_FAKE_PROVIDER_ONLY", source)
        self.assertIn("evil.example", source)
        self.assertIn("1.1.1.1", source)
        self.assertNotIn("ANTHROPIC_API_KEY", source)

    def test_systemd_service_joins_the_exact_network_namespace(self):
        command = network._systemd_command(
            "bantay-test",
            Path("/run/netns/bn-test"),
            Path("/run/work"),
            Path("/run/home"),
            Path("/run/scratch"),
            Path("/run/other"),
            network.HOST_ADDRESS,
            "print('fake only')",
            40000,
            3131,
            "bantay-test-network",
        )
        self.assertIn("--property=NetworkNamespacePath=/run/netns/bn-test", command)
        self.assertIn("--property=IPAddressAllow=169.254.240.1/32", command)
        self.assertIn("--property=IPAddressDeny=any", command)
        self.assertIn("--property=RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", command)
        self.assertIn("--property=NoNewPrivileges=yes", command)
        self.assertIn("--property=CapabilityBoundingSet=", command)

    def test_network_topology_has_no_default_route_and_host_side_broker_only(self):
        source = Path(network.__file__).read_text(encoding="utf-8")
        self.assertIn('["ip", "-n", namespace, "route", "show", "default"]', source)
        self.assertIn('["ip", "-n", namespace, "-6", "route", "show", "default"]', source)
        self.assertIn('"tcp", "dport", str(BROKER_PORT), "accept"', source)
        self.assertIn('"iifname", host_veth, "drop"', source)
        self.assertIn('"forward", "iifname", host_veth, "drop"', source)

    def test_broker_runs_as_separate_non_root_service_with_pinned_egress(self):
        command = network._broker_service_command(
            "bantay-proxy",
            Path("/run/bantay/broker-code"),
            network.HOST_ADDRESS,
            network.AGENT_ADDRESS,
            40000,
            "bantay-proxy-unit",
        )
        self.assertIn("--property=User=bantay-proxy", command)
        self.assertIn("--property=NoNewPrivileges=yes", command)
        self.assertIn("--property=ProtectSystem=strict", command)
        self.assertIn("--property=IPAddressAllow=127.0.0.1/32 169.254.240.2/32", command)
        self.assertIn("--property=IPAddressDeny=any", command)

    def test_agent_waits_for_broker_listener_readiness_not_only_unit_activation(self):
        source = Path(network.__file__).read_text(encoding="utf-8")
        self.assertIn("'event':'broker_ready'", source)
        self.assertIn('"event": "broker_ready"', source)
        self.assertIn("_wait_unit_active(broker_unit)", source)

    def test_agent_and_broker_use_distinct_systemd_services(self):
        source = Path(network.__file__).read_text(encoding="utf-8")
        self.assertIn('broker_unit = unit + "-broker"', source)
        self.assertIn("_wait_unit_active(broker_unit)", source)
        self.assertIn('["systemctl", "stop", f"{broker_unit}.service"]', source)
        self.assertNotIn("broker = ProviderEgressBroker(", source)


    def test_fake_preflight_uses_no_public_provider_address_or_live_api(self):
        source = Path(network.__file__).read_text(encoding="utf-8")
        command = network._broker_service_command(
            "bantay-proxy", Path("/run/bantay/broker-code"), network.HOST_ADDRESS,
            network.AGENT_ADDRESS, 40000, "bantay-proxy-unit",
        )
        broker_code = command[command.index("-c") + 1]
        self.assertIn('[sys.argv[5]]', broker_code)
        self.assertIn('"127.0.0.1"', command)
        self.assertIn("_test_only_allow_non_global=True", broker_code)
        self.assertIn("real_provider_contacted", source)
        self.assertIn('"real_provider_contacted": False', source)
        self.assertIn('"real_agent_started": False', source)


if __name__ == "__main__":
    unittest.main()
