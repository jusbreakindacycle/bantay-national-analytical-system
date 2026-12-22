#!/usr/bin/env python3
"""Fake-only network-namespace preflight for the BANTAY provider egress path.

Creates a disposable network namespace with no default route, a veth pair, an
nftables input/forward deny policy, and a single host-side broker port. A
transient non-root systemd service joins that namespace and is allowed to
connect only to the host broker address. The broker uses the production
CONNECT implementation but is injected with a local fake upstream.

No DNS lookup, public connection, provider token, or real model call occurs.
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


BROKER_PORT = 3128
BLOCKED_HOST_PORT = 3131
HOST_ADDRESS = "169.254.240.1"
AGENT_ADDRESS = "169.254.240.2"
NETWORK_PREFIX = "169.254.240.0/30"
NETWORK_TIMEOUT_SECONDS = 60


class NetworkPreflightError(RuntimeError):
    """The host cannot enforce the private agent network and broker-only path."""


def _run(argv: list[str], timeout: int = 15, check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NetworkPreflightError(f"command failed to execute: {argv[0]}: {exc}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().replace("\n", " ")[:500]
        raise NetworkPreflightError(f"{' '.join(argv[:4])} failed (exit {result.returncode}): {detail}")
    return result


class _FakeUpstream:
    """A local-only fake TLS endpoint. It accepts tunnel bytes and returns a marker."""

    def __init__(self):
        self.received = bytearray()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.server.settimeout(0.2)
        while not self.closed.is_set():
            try:
                conn, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                try:
                    block = conn.recv(4096)
                    self.received.extend(block)
                    conn.sendall(b"BANTAY_FAKE_PROVIDER_ONLY")
                except OSError:
                    pass

    def close(self):
        self.closed.set()
        self.server.close()
        self.thread.join(timeout=2)



def _broker_service_command(user: str, code_dir: Path, host_ip: str, client_ip: str,
                            upstream_port: int, unit: str) -> list[str]:
    """Start the broker as a separate non-root service with a narrow egress allow-list."""
    code = (
        "import sys,time,json; "
        "sys.path.insert(0, sys.argv[1]); "
        "from agent_egress_proxy import ProviderEgressBroker; "
        "b=ProviderEgressBroker(sys.argv[2],int(sys.argv[3]),sys.argv[4],[sys.argv[5]],"
        "upstream_port=int(sys.argv[6]),"
        "logger=lambda e:print(json.dumps(e,sort_keys=True),flush=True),"
        "_test_only_allow_non_global=True); "
        "b.start(); time.sleep(3600)"
    )
    return [
        "systemd-run", "--quiet", "--collect", "--service-type=exec", f"--unit={unit}",
        f"--property=User={user}",
        f"--property=Group={user}",
        "--property=WorkingDirectory=/",
        f"--property=ReadOnlyPaths={code_dir}",
        "--property=ProtectSystem=strict",
        "--property=ProtectHome=yes",
        "--property=PrivateTmp=yes",
        "--property=PrivateDevices=yes",
        "--property=NoNewPrivileges=yes",
        "--property=CapabilityBoundingSet=",
        "--property=AmbientCapabilities=",
        "--property=ProtectKernelTunables=yes",
        "--property=ProtectKernelModules=yes",
        "--property=ProtectControlGroups=yes",
        "--property=ProtectProc=invisible",
        "--property=ProcSubset=pid",
        "--property=SystemCallFilter=~@mount",
        f"--property=IPAddressAllow=127.0.0.1/32 {client_ip}/32",
        "--property=IPAddressDeny=any",
        "--property=RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        "--property=CPUQuota=50%",
        "--property=MemoryMax=256M",
        "--property=TasksMax=16",
        "--property=RuntimeMaxSec=60s",
        "--property=KillMode=control-group",
        "--property=SendSIGKILL=yes",
        "--property=UMask=0077",
        "--setenv=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv=PYTHONDONTWRITEBYTECODE=1",
        "--",
        sys.executable, "-c", code,
        str(code_dir), host_ip, str(BROKER_PORT), f"{client_ip}/32", "127.0.0.1", str(upstream_port),
    ]


def _wait_unit_active(unit: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["systemctl", "is-active", f"{unit}.service"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        last = (result.stdout or result.stderr).strip()
        if result.returncode == 0 and last == "active":
            return
        if last in {"failed", "inactive"}:
            break
        time.sleep(0.2)
    journal = subprocess.run(
        ["journalctl", "-u", f"{unit}.service", "--no-pager", "-n", "60", "-o", "cat"],
        capture_output=True, text=True, timeout=10, check=False,
    )
    raise NetworkPreflightError(
        f"broker service did not become active ({last}): {(journal.stdout or journal.stderr)[-5000:]}"
    )



def _network_probe_script() -> str:
    return r'''
import socket
import ssl
import sys

def client_hello(server_name):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    wrapped = context.wrap_bio(incoming, outgoing, server_side=False, server_hostname=server_name)
    try:
        wrapped.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()

host, proxy_port, blocked_port = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
if __import__("os").getuid() == 0:
    raise SystemExit("network probe ran as root")

# The only permitted network destination is the host-side broker address.
s = socket.create_connection((host, proxy_port), timeout=3)
s.settimeout(3)
s.sendall(
    b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
    b"Host: api.anthropic.com:443\r\n\r\n"
)
data = bytearray()
while b"\r\n\r\n" not in data:
    block = s.recv(4096)
    if not block:
        raise SystemExit("broker closed before its CONNECT response")
    data.extend(block)
header, remainder = bytes(data).split(b"\r\n\r\n", 1)
if b"200 Connection Established" not in header:
    raise SystemExit("the approved broker CONNECT was not accepted")
s.sendall(client_hello("api.anthropic.com"))
while b"BANTAY_FAKE_PROVIDER_ONLY" not in remainder:
    block = s.recv(4096)
    if not block:
        raise SystemExit("the fake provider marker did not traverse the broker")
    remainder += block
s.close()

# The same broker must refuse every host other than the exact API hostname.
s = socket.create_connection((host, proxy_port), timeout=3)
s.settimeout(3)
s.sendall(
    b"CONNECT evil.example:443 HTTP/1.1\r\n"
    b"Host: evil.example:443\r\n\r\n"
)
response = s.recv(1024)
s.close()
if b"403 Forbidden" not in response:
    raise SystemExit("the broker did not refuse a disallowed hostname")

# The agent namespace has no default route and only one host-side veth address.
# A public IP and a second host port must both be unreachable.
def must_be_denied(destination, port):
    try:
        probe = socket.create_connection((destination, port), timeout=2)
    except OSError:
        return
    else:
        probe.close()
        raise SystemExit("disallowed network destination unexpectedly reachable")

must_be_denied("1.1.1.1", 443)
must_be_denied(host, blocked_port)
try:
    must_be_denied("2606:4700:4700::1111", 443)
except OSError:
    pass
except Exception as exc:
    # A missing IPv6 route or address-family denial is an acceptable deny.
    if "unexpectedly reachable" in str(exc):
        raise

print("BANTAY_PROVIDER_ONLY_NETWORK_PREFLIGHT_PASS", flush=True)
'''


def _start_blocked_listener(host: str, port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, port))
    listener.listen(1)
    listener.settimeout(0.5)
    return listener


def _systemd_command(user: str, namespace_path: Path, work: Path, home: Path, scratch: Path,
                     other: Path, host_ip: str, script: str, fake_port: int, blocked_port: int,
                     unit: str) -> list[str]:
    return [
        "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec",
        f"--unit={unit}",
        f"--property=User={user}",
        f"--property=Group={user}",
        f"--property=WorkingDirectory={work}",
        f"--property=ReadWritePaths={work} {home} {scratch}",
        f"--property=InaccessiblePaths={other} /root /home -/var/run/docker.sock -/run/docker.sock",
        f"--property=NetworkNamespacePath={namespace_path}",
        f"--property=IPAddressAllow={host_ip}/32",
        "--property=IPAddressDeny=any",
        "--property=RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        "--property=ProtectSystem=strict",
        "--property=ProtectHome=yes",
        "--property=PrivateTmp=yes",
        "--property=PrivateDevices=yes",
        "--property=NoNewPrivileges=yes",
        "--property=CapabilityBoundingSet=",
        "--property=AmbientCapabilities=",
        "--property=ProtectKernelTunables=yes",
        "--property=ProtectKernelModules=yes",
        "--property=ProtectControlGroups=yes",
        "--property=ProtectProc=invisible",
        "--property=ProcSubset=pid",
        "--property=SystemCallFilter=~@mount",
        "--property=CPUQuota=100%",
        "--property=MemoryMax=512M",
        "--property=TasksMax=32",
        "--property=RuntimeMaxSec=30s",
        "--property=KillMode=control-group",
        "--property=SendSIGKILL=yes",
        "--property=UMask=0077",
        f"--setenv=HOME={home}",
        "--setenv=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv=PYTHONDONTWRITEBYTECODE=1",
        "--",
        sys.executable,
        "-c",
        script,
        host_ip,
        str(BROKER_PORT),
        str(blocked_port),
    ]


def run_network_preflight(timeout: int = NETWORK_TIMEOUT_SECONDS) -> dict:
    if os.geteuid() != 0:
        raise NetworkPreflightError("preflight must run under the host controller with root privileges")
    for binary in ("ip", "nft", "systemd-run", "systemctl", "useradd", "userdel"):
        if shutil.which(binary) is None:
            raise NetworkPreflightError(f"required host utility is missing: {binary}")
    systemd = _run(["systemctl", "show-environment"], timeout=10, check=False)
    if systemd.returncode != 0:
        raise NetworkPreflightError("system systemd manager is unavailable")

    suffix = secrets.token_hex(3)
    user = f"bnnet{os.getpid()}{suffix}"
    namespace = f"bn{os.getpid() % 100000}{suffix}"
    host_veth = f"bh{suffix}"
    agent_veth = f"ba{suffix}"
    table = f"bn{suffix}"
    unit = f"bantay-net-preflight-{os.getpid()}-{suffix}"
    namespace_path = Path("/run/netns") / namespace
    base = Path(tempfile.mkdtemp(prefix=f"bantay-net-{suffix}-", dir="/run"))
    work, home, scratch, other = (base / name for name in ("work", "home", "scratch", "other"))
    created_user = False
    broker_user = f"bnp{os.getpid()}{suffix}"
    created_broker_user = False
    namespace_created = False
    firewall_created = False
    fake_upstream = _FakeUpstream()
    blocked_listener: socket.socket | None = None
    broker_code_dir = base / "broker-code"
    broker_unit = unit + "-broker"
    try:
        for directory in (work, home, scratch, other):
            directory.mkdir(mode=0o700)

        add = _run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin",
                    "--user-group", user], timeout=10, check=False)
        if add.returncode != 0:
            raise NetworkPreflightError(f"could not create a dedicated network probe account: {add.stderr.strip()[:200]}")
        created_user = True
        account = pwd.getpwnam(user)
        os.chmod(base, 0o711)  # agent and broker may traverse, neither may list or write the run root
        for directory in (work, home, scratch, other):
            os.chown(directory, account.pw_uid, account.pw_gid)

        # Give the broker a root-owned read-only copy of its code, never the repository mount.
        broker_code_dir.mkdir(mode=0o555)
        shutil.copyfile(Path(__file__).with_name("agent_egress_proxy.py"),
                        broker_code_dir / "agent_egress_proxy.py")
        (broker_code_dir / "agent_egress_proxy.py").chmod(0o444)
        broker_code_dir.chmod(0o555)
        add_broker = _run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin",
                           "--user-group", broker_user], timeout=10, check=False)
        if add_broker.returncode != 0:
            raise NetworkPreflightError(f"could not create dedicated broker account: {add_broker.stderr.strip()[:200]}")
        created_broker_user = True

        # Dedicated namespace, connected to the host only by one point-to-point veth.
        _run(["ip", "netns", "add", namespace])
        namespace_created = True
        _run(["ip", "link", "add", host_veth, "type", "veth", "peer", "name", agent_veth])
        _run(["ip", "link", "set", agent_veth, "netns", namespace])
        _run(["ip", "addr", "add", f"{HOST_ADDRESS}/30", "dev", host_veth])
        _run(["ip", "link", "set", host_veth, "up"])
        _run(["ip", "-n", namespace, "link", "set", "lo", "up"])
        _run(["ip", "-n", namespace, "addr", "add", f"{AGENT_ADDRESS}/30", "dev", agent_veth])
        _run(["ip", "-n", namespace, "link", "set", agent_veth, "up"])

        default_v4 = _run(["ip", "-n", namespace, "route", "show", "default"], check=False).stdout.strip()
        default_v6 = _run(["ip", "-n", namespace, "-6", "route", "show", "default"], check=False).stdout.strip()
        if default_v4 or default_v6:
            raise NetworkPreflightError(f"agent namespace unexpectedly has a default route: {default_v4} {default_v6}")

        # Host firewall accepts exactly the broker port from this namespace and
        # drops all other packets arriving from the agent veth. It also forbids
        # forwarding from that interface.
        _run(["nft", "add", "table", "inet", table])
        firewall_created = True
        _run(["nft", "add", "chain", "inet", table, "input",
              "{ type filter hook input priority -5; policy accept; }"])
        _run(["nft", "add", "chain", "inet", table, "forward",
              "{ type filter hook forward priority -5; policy accept; }"])
        _run(["nft", "add", "rule", "inet", table, "input", "iifname", host_veth,
              "ip", "saddr", AGENT_ADDRESS, "ip", "daddr", HOST_ADDRESS,
              "tcp", "dport", str(BROKER_PORT), "accept"])
        _run(["nft", "add", "rule", "inet", table, "input", "iifname", host_veth, "drop"])
        _run(["nft", "add", "rule", "inet", table, "forward", "iifname", host_veth, "drop"])

        blocked_listener = _start_blocked_listener(HOST_ADDRESS, BLOCKED_HOST_PORT)
        broker_command = _broker_service_command(
            broker_user, broker_code_dir, HOST_ADDRESS, AGENT_ADDRESS, fake_upstream.port, broker_unit
        )
        broker_result = subprocess.run(
            broker_command, capture_output=True, text=True, timeout=15, check=False
        )
        if broker_result.returncode != 0:
            raise NetworkPreflightError(
                f"broker systemd service refused to start: {(broker_result.stderr or broker_result.stdout).strip()[:1200]}"
            )
        _wait_unit_active(broker_unit)

        # Verify the broker has a listening socket before handing it to the agent
        # namespace. The host-side source is intentionally outside the agent CIDR,
        # so the broker should accept TCP and then refuse the CONNECT with 403.
        try:
            with socket.create_connection((HOST_ADDRESS, BROKER_PORT), timeout=3) as host_probe:
                host_probe.settimeout(3)
                host_probe.sendall(
                    b"CONNECT api.anthropic.com:443 HTTP/1.1\\r\\n"
                    b"Host: api.anthropic.com:443\\r\\n\\r\\n"
                )
                host_response = host_probe.recv(1024)
        except OSError as exc:
            journal = subprocess.run(
                ["journalctl", "-u", f"{broker_unit}.service", "--no-pager", "-n", "80", "-o", "cat"],
                capture_output=True, text=True, timeout=10, check=False,
            )
            raise NetworkPreflightError(
                f"broker unit is active but its host-side listener is unreachable: {exc}; "
                f"journal: {(journal.stdout or journal.stderr)[-5000:]}"
            ) from exc
        if b"403 Forbidden" not in host_response:
            raise NetworkPreflightError(
                f"broker listener did not enforce the agent source CIDR on host probe: {host_response[:300]!r}"
            )

        command = _systemd_command(user, namespace_path, work, home, scratch, other,
                                   HOST_ADDRESS, _network_probe_script(), fake_upstream.port,
                                   BLOCKED_HOST_PORT, unit)
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        if result.returncode != 0:
            diagnostics = [result.stderr or "", result.stdout or ""]
            for diagnostic in (
                ["systemctl", "show", f"{unit}.service", "-p", "Result", "-p", "ExecMainCode",
                 "-p", "ExecMainStatus", "-p", "StatusText"],
                ["journalctl", "-u", f"{unit}.service", "--no-pager", "-n", "80", "-o", "cat"],
                ["systemctl", "show", f"{broker_unit}.service", "-p", "Result", "-p", "ExecMainCode",
                 "-p", "ExecMainStatus", "-p", "StatusText", "-p", "ExecStart"],
                ["journalctl", "-u", f"{broker_unit}.service", "--no-pager", "-n", "100", "-o", "cat"],
                ["ip", "addr", "show", "dev", host_veth],
                ["nft", "list", "table", "inet", table],
            ):
                try:
                    captured = subprocess.run(diagnostic, capture_output=True, text=True, timeout=10, check=False)
                    diagnostics.append(captured.stdout[-5000:])
                except (OSError, subprocess.TimeoutExpired) as exc:
                    diagnostics.append(f"diagnostic unavailable: {exc}")
            raise NetworkPreflightError(
                f"network namespace service failed (exit {result.returncode}): "
                + " | ".join(x.replace("\n", " ") for x in diagnostics if x.strip())[:8000]
            )
        if "BANTAY_PROVIDER_ONLY_NETWORK_PREFLIGHT_PASS" not in result.stdout:
            raise NetworkPreflightError("network namespace probe exited without its success marker")
        subprocess.run(["systemctl", "stop", f"{broker_unit}.service"],
                       capture_output=True, text=True, timeout=10, check=False)
        broker_journal = subprocess.run(
            ["journalctl", "-u", f"{broker_unit}.service", "--no-pager", "-n", "100", "-o", "cat"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        broker_events: list[dict] = []
        for line in (broker_journal.stdout or "").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and "decision" in event:
                broker_events.append(event)
        if not any(e.get("decision") == "allow" for e in broker_events):
            raise NetworkPreflightError("separate broker service did not log the allowed fake-provider CONNECT")
        if not any(e.get("decision") == "deny" and e.get("reason") == "destination is not allow-listed" for e in broker_events):
            raise NetworkPreflightError("separate broker service did not log the disallowed-host refusal")
        if not fake_upstream.received or fake_upstream.received[0] != 22:
            raise NetworkPreflightError("fake provider did not receive the TLS ClientHello tunnel bytes")
        if blocked_listener is not None:
            blocked_listener.settimeout(0.2)
            try:
                blocked_listener.accept()
            except socket.timeout:
                pass
            else:
                raise NetworkPreflightError("a disallowed host-side port accepted a connection from the agent namespace")

        return {
            "result": "PASS",
            "network_namespace": namespace,
            "agent_address": AGENT_ADDRESS,
            "broker_address": f"{HOST_ADDRESS}:{BROKER_PORT}",
            "allowed_destination": "CONNECT api.anthropic.com:443 via fake upstream",
            "direct_ip_egress": "denied; no default route and systemd IPAddressDeny=any",
            "host_access": "only the broker TCP port admitted by nftables",
            "broker_service": "separate non-root systemd unit; egress allow-list limited to loopback fake upstream and agent veth",
            "forwarding": "denied from the agent veth",
            "real_provider_contacted": False,
            "real_agent_started": False,
        }
    finally:
        try:
            subprocess.run(["systemctl", "stop", f"{unit}.service"], capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        subprocess.run(["systemctl", "stop", f"{broker_unit}.service"],
                       capture_output=True, text=True, timeout=10, check=False)
        if blocked_listener is not None:
            blocked_listener.close()
        fake_upstream.close()
        if firewall_created:
            subprocess.run(["nft", "delete", "table", "inet", table], capture_output=True, text=True, timeout=10, check=False)
        if namespace_created:
            subprocess.run(["ip", "netns", "del", namespace], capture_output=True, text=True, timeout=10, check=False)
        subprocess.run(["ip", "link", "del", host_veth], capture_output=True, text=True, timeout=10, check=False)
        if created_broker_user:
            subprocess.run(["userdel", broker_user], capture_output=True, text=True, timeout=10, check=False)
        if created_user:
            subprocess.run(["userdel", user], capture_output=True, text=True, timeout=10, check=False)
        shutil.rmtree(base, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=NETWORK_TIMEOUT_SECONDS)
    args = parser.parse_args(argv)
    try:
        result = run_network_preflight(args.timeout)
    except (NetworkPreflightError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
