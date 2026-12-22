"""Tests for the provider-only CONNECT broker. All upstream traffic uses a local fake socket."""
import socket
import threading
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))
import agent_egress_proxy as proxy  # noqa: E402


class FakeUpstream:
    def __init__(self, response=b"fake-provider-response"):
        self.response = response
        self.received = bytearray()
        self.connections = 0
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.server.settimeout(0.2)
        while not self.stop.is_set():
            try:
                conn, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.connections += 1
            with conn:
                conn.settimeout(2)
                try:
                    while True:
                        block = conn.recv(4096)
                        if not block:
                            break
                        self.received.extend(block)
                        if len(self.received) >= 4:
                            conn.sendall(self.response)
                            break
                except OSError:
                    pass

    def close(self):
        self.stop.set()
        self.server.close()
        self.thread.join(timeout=2)


def client_hello(server_name="api.anthropic.com"):
    import ssl
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    incoming = ssl.MemoryBIO()
    outgoing = ssl.MemoryBIO()
    wrapped = context.wrap_bio(incoming, outgoing, server_side=False, server_hostname=server_name)
    try:
        wrapped.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.upstream = FakeUpstream()
        self.broker = proxy.ProviderEgressBroker(
            "127.0.0.1",
            0,
            "127.0.0.1/32",
            ["127.0.0.1"],
            upstream_port=self.upstream.port,
            logger=self.events.append,
            _test_only_allow_non_global=True,
        )
        self.host, self.port = self.broker.start()

    def tearDown(self):
        self.broker.close()
        self.upstream.close()

    def request(self, raw: bytes, sni="api.anthropic.com") -> bytes:
        client = socket.create_connection((self.host, self.port), timeout=3)
        client.settimeout(3)
        client.sendall(raw)
        response = bytearray()
        try:
            while b"\\r\\n\\r\\n" not in response:
                block = client.recv(4096)
                if not block:
                    break
                response.extend(block)
            if b"200 Connection Established\\r\\n" in response:
                client.sendall(client_hello(sni))
                while b"fake-provider-response" not in response:
                    block = client.recv(4096)
                    if not block:
                        break
                    response.extend(block)
        finally:
            client.close()
        return bytes(response)

    def test_allowed_connect_tunnels_tls_bytes_to_pinned_fake_upstream(self):
        response = self.request(
            b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
            b"Host: api.anthropic.com:443\r\n"
            b"\r\n"
            b"PING"
        )
        self.assertIn(b"200 Connection Established", response)
        self.assertIn(b"fake-provider-response", response)
        self.assertEqual(bytes(self.upstream.received[:1]), b"\\x16")
        self.assertEqual(self.events[-1]["decision"], "allow")
        self.assertEqual(self.events[-1]["destination"], "api.anthropic.com:443")

    def test_tls_sni_must_match_even_when_connect_authority_is_allowed(self):
        before = self.upstream.connections
        response = self.request(
            b"CONNECT api.anthropic.com:443 HTTP/1.1\\r\\nHost: api.anthropic.com:443\\r\\n\\r\\n",
            sni="evil.example",
        )
        self.assertIn(b"200 Connection Established", response)
        self.assertEqual(self.upstream.connections, before)
        self.assertEqual(self.events[-1]["decision"], "deny")
        self.assertEqual(self.events[-1]["reason"], "TLS SNI is not allow-listed")

    def test_disallowed_hostname_is_refused_without_upstream_connection(self):
        before = self.upstream.connections
        response = self.request(b"CONNECT evil.example:443 HTTP/1.1\r\nHost: evil.example:443\r\n\r\n")
        self.assertIn(b"403 Forbidden", response)
        self.assertEqual(self.upstream.connections, before)
        self.assertEqual(self.events[-1]["decision"], "deny")

    def test_wrong_port_is_refused(self):
        before = self.upstream.connections
        response = self.request(b"CONNECT api.anthropic.com:8443 HTTP/1.1\r\nHost: api.anthropic.com:8443\r\n\r\n")
        self.assertIn(b"403 Forbidden", response)
        self.assertEqual(self.upstream.connections, before)

    def test_ip_literal_target_is_refused(self):
        before = self.upstream.connections
        response = self.request(b"CONNECT 1.1.1.1:443 HTTP/1.1\r\nHost: 1.1.1.1:443\r\n\r\n")
        self.assertIn(b"403 Forbidden", response)
        self.assertEqual(self.upstream.connections, before)

    def test_non_connect_method_is_refused(self):
        response = self.request(b"GET http://api.anthropic.com/ HTTP/1.1\r\nHost: api.anthropic.com\r\n\r\n")
        self.assertIn(b"405 Method Not Allowed", response)

    def test_host_header_must_match_authority(self):
        response = self.request(
            b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
            b"Host: evil.example:443\r\n\r\n"
        )
        self.assertIn(b"400 Bad Request", response)

    def test_duplicate_and_body_headers_are_refused(self):
        duplicate = (
            b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
            b"Host: api.anthropic.com:443\r\n"
            b"Host: evil.example:443\r\n\r\n"
        )
        self.assertIn(b"400 Bad Request", self.request(duplicate))
        body = (
            b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
            b"Host: api.anthropic.com:443\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
        )
        self.assertIn(b"400 Bad Request", self.request(body))

    def test_proxy_auth_secrets_are_never_logged(self):
        secret = b"Bearer synthetic-never-log-this"
        response = self.request(
            b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
            b"Host: api.anthropic.com:443\r\n"
            b"Proxy-Authorization: " + secret + b"\r\n\r\nPING"
        )
        self.assertIn(b"200 Connection Established", response)
        log_text = repr(self.events)
        self.assertNotIn(secret.decode(), log_text)

    def test_pinned_upstream_config_requires_global_addresses_in_production(self):
        with self.assertRaises(proxy.ProxyConfigError):
            proxy.parse_upstream_ips(["127.0.0.1"])
        with self.assertRaises(proxy.ProxyConfigError):
            proxy.parse_upstream_ips(["169.254.169.254"])
        self.assertEqual(proxy.parse_upstream_ips(["1.1.1.1"]), ("1.1.1.1",))

    def test_agent_source_cidr_is_enforced(self):
        outsider = proxy.ProviderEgressBroker(
            "127.0.0.1", 0, "192.0.2.10/32", ["127.0.0.1"],
            upstream_port=self.upstream.port, _test_only_allow_non_global=True,
        )
        host, port = outsider.start()
        before = self.upstream.connections
        try:
            client = socket.create_connection((host, port), timeout=3)
            client.settimeout(3)
            with client:
                response = client.recv(1024)
            self.assertIn(b"403 Forbidden", response)
            self.assertEqual(self.upstream.connections, before)
        finally:
            outsider.close()


if __name__ == "__main__":
    unittest.main()
