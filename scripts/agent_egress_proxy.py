#!/usr/bin/env python3
"""BANTAY provider-only HTTP CONNECT egress broker.

The broker is deliberately a raw TLS tunnel. It does not terminate TLS, inspect
HTTP payloads, log headers, or log request/response bodies. It accepts only
CONNECT api.anthropic.com:443 from an explicitly configured agent subnet and
connects only to a host-controller-supplied list of pinned global IP addresses.

DNS resolution belongs to the trusted host controller, outside this process.
The broker never resolves a hostname. Real provider connectivity is not enabled
by pull-request CI; tests use an injected local fake upstream.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import select
import socket
import socketserver
import threading
import time
from dataclasses import dataclass
from typing import Callable

ALLOWED_HOST = "api.anthropic.com"
ALLOWED_PORT = 443
MAX_HEADER_BYTES = 16 * 1024
MAX_CONNECTIONS = 16
DEFAULT_IDLE_TIMEOUT = 300.0
DEFAULT_CONNECT_TIMEOUT = 8.0
DEFAULT_MAX_TUNNEL_BYTES = 100 * 1024 * 1024


class ProxyConfigError(ValueError):
    """The egress policy is invalid or too broad."""


class ProxyProtocolError(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class ConnectRequest:
    authority: str
    trailing_bytes: bytes


def _parse_ip(value: str, *, allow_non_global: bool = False) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise ProxyConfigError(f"invalid upstream IP address: {value!r}") from exc
    if not allow_non_global and not address.is_global:
        raise ProxyConfigError(f"upstream IP must be globally routable: {value!r}")
    if address.is_multicast or address.is_unspecified:
        raise ProxyConfigError(f"upstream IP is not a usable unicast destination: {value!r}")
    return address


def parse_upstream_ips(values: list[str]) -> tuple[str, ...]:
    """Validate a host-controller-supplied provider IP set. This never performs DNS."""
    if not values:
        raise ProxyConfigError("at least one pinned provider IP is required")
    addresses = tuple(dict.fromkeys(str(_parse_ip(value)) for value in values))
    return addresses


def parse_connect_request(header: bytes) -> ConnectRequest:
    """Parse a single bounded CONNECT header and preserve any TLS bytes read with it."""
    marker = b"\r\n\r\n"
    split_at = header.find(marker)
    if split_at < 0:
        raise ProxyProtocolError(400, "incomplete request header")
    head = header[:split_at]
    trailing = header[split_at + len(marker):]
    if len(head) > MAX_HEADER_BYTES:
        raise ProxyProtocolError(431, "request header too large")
    try:
        lines = head.decode("iso-8859-1").split("\r\n")
    except UnicodeDecodeError as exc:
        raise ProxyProtocolError(400, "invalid request encoding") from exc
    if not lines:
        raise ProxyProtocolError(400, "missing request line")
    parts = lines[0].split()
    if len(parts) != 3:
        raise ProxyProtocolError(400, "malformed request line")
    method, authority, version = parts
    if method != "CONNECT":
        raise ProxyProtocolError(405, "only CONNECT is supported")
    if version not in {"HTTP/1.0", "HTTP/1.1"}:
        raise ProxyProtocolError(505, "unsupported HTTP version")
    if authority.lower() != f"{ALLOWED_HOST}:{ALLOWED_PORT}":
        raise ProxyProtocolError(403, "destination is not allow-listed")

    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line or line[0] in " \t" or ":" not in line:
            raise ProxyProtocolError(400, "malformed header")
        name, value = line.split(":", 1)
        name = name.strip().lower()
        value = value.strip()
        if not re.fullmatch(r"[a-z0-9!#$%&'*+.^_\x60|~-]+", name):
            raise ProxyProtocolError(400, "invalid header name")
        if name in headers:
            raise ProxyProtocolError(400, "duplicate header")
        headers[name] = value

    if "transfer-encoding" in headers:
        raise ProxyProtocolError(400, "CONNECT request bodies are not accepted")
    if "content-length" in headers:
        if headers["content-length"] != "0":
            raise ProxyProtocolError(400, "CONNECT request bodies are not accepted")
    if "host" in headers and headers["host"].lower() != authority.lower():
        raise ProxyProtocolError(400, "Host header does not match CONNECT authority")
    return ConnectRequest(authority=authority, trailing_bytes=trailing)


def parse_client_hello_sni(message: bytes) -> str:
    """Extract exactly one DNS SNI from a complete TLS ClientHello handshake message."""
    if len(message) < 4 or message[0] != 1:
        raise ProxyProtocolError(403, "TLS ClientHello is required")
    declared = int.from_bytes(message[1:4], "big")
    body = message[4:]
    if declared != len(body) or declared > 65536:
        raise ProxyProtocolError(400, "invalid TLS ClientHello length")
    if len(body) < 34:
        raise ProxyProtocolError(400, "truncated TLS ClientHello")
    pos = 34
    if pos >= len(body):
        raise ProxyProtocolError(400, "truncated TLS session id")
    session_len = body[pos]
    pos += 1 + session_len
    if pos + 2 > len(body):
        raise ProxyProtocolError(400, "truncated TLS cipher suites")
    cipher_len = int.from_bytes(body[pos:pos + 2], "big")
    pos += 2 + cipher_len
    if pos >= len(body):
        raise ProxyProtocolError(400, "truncated TLS compression methods")
    compression_len = body[pos]
    pos += 1 + compression_len
    if pos + 2 > len(body):
        raise ProxyProtocolError(400, "TLS ClientHello has no extensions")
    extension_len = int.from_bytes(body[pos:pos + 2], "big")
    pos += 2
    if pos + extension_len != len(body):
        raise ProxyProtocolError(400, "invalid TLS extension length")

    end = pos + extension_len
    names: list[str] = []
    while pos < end:
        if pos + 4 > end:
            raise ProxyProtocolError(400, "truncated TLS extension")
        kind = int.from_bytes(body[pos:pos + 2], "big")
        size = int.from_bytes(body[pos + 2:pos + 4], "big")
        pos += 4
        value = body[pos:pos + size]
        if len(value) != size:
            raise ProxyProtocolError(400, "truncated TLS extension data")
        pos += size
        if kind != 0:
            continue
        if len(value) < 2:
            raise ProxyProtocolError(400, "invalid TLS server_name extension")
        list_len = int.from_bytes(value[:2], "big")
        if list_len != len(value) - 2:
            raise ProxyProtocolError(400, "invalid TLS server_name list length")
        p = 2
        while p < len(value):
            if p + 3 > len(value):
                raise ProxyProtocolError(400, "truncated TLS server_name entry")
            name_type = value[p]
            name_len = int.from_bytes(value[p + 1:p + 3], "big")
            p += 3
            raw_name = value[p:p + name_len]
            if len(raw_name) != name_len:
                raise ProxyProtocolError(400, "truncated TLS server name")
            p += name_len
            if name_type != 0:
                raise ProxyProtocolError(403, "only DNS SNI is accepted")
            try:
                names.append(raw_name.decode("ascii").lower())
            except UnicodeDecodeError as exc:
                raise ProxyProtocolError(400, "non-ASCII TLS server name") from exc
    if len(names) != 1:
        raise ProxyProtocolError(403, "exactly one TLS DNS SNI is required")
    if names[0] != ALLOWED_HOST:
        raise ProxyProtocolError(403, "TLS SNI is not allow-listed")
    return names[0]


def read_tls_client_hello(client: socket.socket, initial: bytes = b"", timeout: float = 10.0) -> bytes:
    """Read and validate TLS ClientHello. Return the original wire bytes unchanged."""
    deadline = time.monotonic() + timeout
    wire = bytearray(initial)
    record_offset = 0
    handshake = bytearray()
    while time.monotonic() < deadline:
        while len(wire) - record_offset >= 5:
            content_type = wire[record_offset]
            version = wire[record_offset + 1:record_offset + 3]
            record_len = int.from_bytes(wire[record_offset + 3:record_offset + 5], "big")
            if content_type != 22 or version[0] != 3 or record_len > 18432:
                raise ProxyProtocolError(403, "TLS handshake record is required")
            record_end = record_offset + 5 + record_len
            if len(wire) < record_end:
                break
            handshake.extend(wire[record_offset + 5:record_end])
            record_offset = record_end
            if len(handshake) >= 4:
                if handshake[0] != 1:
                    raise ProxyProtocolError(403, "TLS ClientHello is required")
                message_len = int.from_bytes(handshake[1:4], "big")
                if message_len > 65536:
                    raise ProxyProtocolError(400, "TLS ClientHello exceeds size limit")
                if len(handshake) >= 4 + message_len:
                    parse_client_hello_sni(bytes(handshake[:4 + message_len]))
                    return bytes(wire)
        if len(wire) > 128 * 1024:
            raise ProxyProtocolError(431, "TLS ClientHello exceeds buffer limit")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        client.settimeout(remaining)
        try:
            block = client.recv(4096)
        except socket.timeout as exc:
            raise ProxyProtocolError(408, "TLS ClientHello timed out") from exc
        if not block:
            raise ProxyProtocolError(400, "client closed before TLS ClientHello")
        wire.extend(block)
    raise ProxyProtocolError(408, "TLS ClientHello timed out")


class _ThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False


class ProviderEgressBroker:
    """Small, bounded CONNECT broker with a pinned upstream IP list and source CIDR allow-list."""

    def __init__(
        self,
        bind_host: str,
        bind_port: int,
        client_cidr: str,
        upstream_ips: list[str] | tuple[str, ...],
        *,
        upstream_port: int = ALLOWED_PORT,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
        max_tunnel_bytes: int = DEFAULT_MAX_TUNNEL_BYTES,
        logger: Callable[[dict], None] | None = None,
        _test_only_allow_non_global: bool = False,
    ):
        if not 0 <= int(bind_port) <= 65535 or (int(bind_port) == 0 and not _test_only_allow_non_global):
            raise ProxyConfigError("broker bind port must be between 1 and 65535 (0 is test-only)")
        if int(upstream_port) != ALLOWED_PORT and not _test_only_allow_non_global:
            raise ProxyConfigError("production upstream port is fixed at 443")
        if connect_timeout <= 0 or idle_timeout <= 0 or max_tunnel_bytes <= 0:
            raise ProxyConfigError("timeouts and tunnel byte limit must be positive")
        try:
            self.client_network = ipaddress.ip_network(client_cidr, strict=True)
        except ValueError as exc:
            raise ProxyConfigError(f"invalid agent client CIDR: {client_cidr!r}") from exc
        if self.client_network.version != ipaddress.ip_address(bind_host).version:
            raise ProxyConfigError("broker bind address and agent CIDR must use the same IP family")

        self.bind_host = bind_host
        self.bind_port = int(bind_port)
        self.upstream_port = int(upstream_port)
        self.upstream_ips = tuple(
            str(_parse_ip(value, allow_non_global=_test_only_allow_non_global))
            for value in upstream_ips
        )
        if not self.upstream_ips:
            raise ProxyConfigError("at least one pinned upstream IP is required")
        self.connect_timeout = connect_timeout
        self.idle_timeout = idle_timeout
        self.max_tunnel_bytes = max_tunnel_bytes
        self.logger = logger or (lambda _event: None)
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._server: _ThreadingTCPServer | None = None

        broker = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                if not broker._slots.acquire(blocking=False):
                    broker._send_response(self.request, 503, "broker busy")
                    broker._log("deny", self.client_address[0], "connection_limit", 0, 0)
                    return
                try:
                    broker._handle(self.request, self.client_address)
                finally:
                    broker._slots.release()

        self._handler = Handler

    def _log(self, decision: str, source: str, reason: str, sent: int, received: int) -> None:
        # Only connection metadata is emitted. Never include proxy headers, tokens,
        # prompt bytes, model responses, or TLS tunnel contents.
        self.logger({
            "decision": decision,
            "source_ip": source,
            "destination": f"{ALLOWED_HOST}:{ALLOWED_PORT}",
            "reason": reason,
            "bytes_agent_to_provider": sent,
            "bytes_provider_to_agent": received,
            "utc_epoch": int(time.time()),
        })

    @staticmethod
    def _send_response(client: socket.socket, status: int, reason: str) -> None:
        phrase = {
            400: "Bad Request",
            403: "Forbidden",
            405: "Method Not Allowed",
            431: "Request Header Fields Too Large",
            502: "Bad Gateway",
            503: "Service Unavailable",
            505: "HTTP Version Not Supported",
        }.get(status, "Error")
        body = b""
        payload = (
            f"HTTP/1.1 {status} {phrase}\r\n"
            f"Connection: close\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"X-BANTAY-Policy: provider-only\r\n\r\n"
        ).encode("ascii") + body
        try:
            client.sendall(payload)
        except OSError:
            pass

    def _read_header(self, client: socket.socket) -> bytes:
        client.settimeout(10.0)
        data = bytearray()
        marker = b"\r\n\r\n"
        while marker not in data:
            chunk = client.recv(4096)
            if not chunk:
                raise ProxyProtocolError(400, "client closed before request header")
            data.extend(chunk)
            if len(data) > MAX_HEADER_BYTES + len(marker):
                raise ProxyProtocolError(431, "request header too large")
        return bytes(data)

    def _connect_pinned_upstream(self) -> socket.socket:
        last_error: OSError | None = None
        for value in self.upstream_ips:
            address = ipaddress.ip_address(value)
            family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
            upstream = socket.socket(family, socket.SOCK_STREAM)
            upstream.settimeout(self.connect_timeout)
            try:
                if family == socket.AF_INET6:
                    upstream.connect((value, self.upstream_port, 0, 0))
                else:
                    upstream.connect((value, self.upstream_port))
                upstream.settimeout(None)
                return upstream
            except OSError as exc:
                last_error = exc
                upstream.close()
        raise OSError(f"all pinned provider IPs failed: {last_error}")

    def _tunnel(self, client: socket.socket, upstream: socket.socket, initial: bytes) -> tuple[int, int]:
        sent = 0
        received = 0
        if initial:
            upstream.sendall(initial)
            sent += len(initial)
        last_activity = time.monotonic()
        peers = (client, upstream)
        while True:
            remaining = self.idle_timeout - (time.monotonic() - last_activity)
            if remaining <= 0:
                break
            readable, _, exceptional = select.select(peers, [], peers, min(remaining, 5.0))
            if exceptional:
                break
            if not readable:
                continue
            ended = False
            for source in readable:
                try:
                    payload = source.recv(32768)
                except OSError:
                    ended = True
                    break
                if not payload:
                    ended = True
                    break
                last_activity = time.monotonic()
                if source is client:
                    sent += len(payload)
                    target = upstream
                else:
                    received += len(payload)
                    target = client
                if sent + received > self.max_tunnel_bytes:
                    return sent, received
                target.sendall(payload)
            if ended:
                break
        return sent, received

    def _handle(self, client: socket.socket, address) -> None:
        source_ip = str(address[0])
        try:
            source = ipaddress.ip_address(source_ip)
        except ValueError:
            self._send_response(client, 403, "invalid client address")
            self._log("deny", source_ip, "invalid_client_address", 0, 0)
            return
        if source not in self.client_network:
            self._send_response(client, 403, "client is outside the agent subnet")
            self._log("deny", source_ip, "source_cidr", 0, 0)
            return

        upstream: socket.socket | None = None
        request: ConnectRequest | None = None
        tunnel_established = False
        try:
            request = parse_connect_request(self._read_header(client))
            # Complete CONNECT, then validate the inner TLS SNI before any
            # upstream socket is opened. TLS remains end-to-end and opaque.
            client.sendall(
                b"HTTP/1.1 200 Connection Established\r\n"
                b"Proxy-Agent: BANTAY-Provider-Only-Broker\r\n\r\n"
            )
            tunnel_established = True
            client_hello = read_tls_client_hello(client, request.trailing_bytes)
            upstream = self._connect_pinned_upstream()
            sent, received = self._tunnel(client, upstream, client_hello)
            self._log("allow", source_ip, "pinned_provider_connect_and_sni", sent, received)
        except ProxyProtocolError as exc:
            if not tunnel_established:
                self._send_response(client, exc.status, exc.reason)
            self._log("deny", source_ip, exc.reason, 0, 0)
        except OSError:
            if upstream is None and not tunnel_established:
                self._send_response(client, 502, "provider connection failed")
            self._log("deny", source_ip, "provider_connect_failed", 0, 0)
        finally:
            if upstream is not None:
                try:
                    upstream.close()
                except OSError:
                    pass
            try:
                client.close()
            except OSError:
                pass

    def start(self) -> tuple[str, int]:
        if self._server is not None:
            raise RuntimeError("broker has already been started")
        self._server = _ThreadingTCPServer((self.bind_host, self.bind_port), self._handler)
        host, port = self._server.server_address[:2]
        threading.Thread(target=self._server.serve_forever, name="bantay-egress-broker", daemon=True).start()
        return str(host), int(port)

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, help="private host-side veth address")
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--client-cidr", required=True, help="exact agent veth CIDR, preferably /32 or /128")
    parser.add_argument("--upstream-ip", action="append", required=True, help="pre-resolved provider IP; repeat for each address")
    args = parser.parse_args(argv)
    try:
        ips = parse_upstream_ips(args.upstream_ip)
        broker = ProviderEgressBroker(args.bind, args.port, args.client_cidr, ips)
    except (ProxyConfigError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "event": "broker_start",
        "bind": f"{args.bind}:{args.port}",
        "client_cidr": args.client_cidr,
        "upstream_host": f"{ALLOWED_HOST}:{ALLOWED_PORT}",
        "pinned_upstream_ip_count": len(ips),
        "tls_termination": False,
    }, sort_keys=True), flush=True)
    broker._server = _ThreadingTCPServer((broker.bind_host, broker.bind_port), broker._handler)
    try:
        broker._server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        broker._server.shutdown()
        broker._server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
