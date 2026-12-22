#!/usr/bin/env python3
"""Fail-closed, fake-only preflight for the BANTAY systemd agent boundary.

This module never starts Claude, never obtains a provider token, and never sends
network traffic. It verifies that a fresh Linux VM can enforce a non-root
systemd service with a narrow writable-path allow-list, hidden host homes,
private devices/tmp, cgroup resource limits, no IP address families, and
whole-cgroup cleanup. A PASS here is necessary but not sufficient for the full
runtime: the provider egress broker and Workload Identity Federation are separate
gates and must be verified before real-agent execution can be enabled.
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 60


class PreflightError(RuntimeError):
    """The host cannot enforce the requested boundary. Real-agent execution must remain refused."""


def _require_root() -> None:
    if os.geteuid() != 0:
        raise PreflightError("preflight must be run by the host controller with root privileges")


def _require_systemd() -> None:
    if not shutil.which("systemd-run") or not shutil.which("systemctl"):
        raise PreflightError("systemd-run and systemctl are required")
    probe = subprocess.run(
        ["systemctl", "show-environment"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if probe.returncode != 0:
        raise PreflightError(f"system systemd manager is unavailable (exit {probe.returncode})")


def _systemd_properties(user: str, work: Path, home: Path, scratch: Path, other: Path) -> list[str]:
    """Build the service properties. This is a real system service, not a user unit or scope."""
    paths = (work, home, scratch, other)
    if any(not p.is_absolute() or any(ch.isspace() for ch in str(p)) for p in paths):
        raise PreflightError("runtime paths must be absolute and contain no whitespace")
    rw = " ".join(str(p) for p in (work, home, scratch))
    properties = [
        f"User={user}",
        f"Group={user}",
        f"WorkingDirectory={work}",
        f"ReadWritePaths={rw}",
        f"InaccessiblePaths={other} /root /home -/var/run/docker.sock -/run/docker.sock",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "NoNewPrivileges=yes",
        "CapabilityBoundingSet=",
        "AmbientCapabilities=",
        "ProtectKernelTunables=yes",
        "ProtectKernelModules=yes",
        "ProtectControlGroups=yes",
        "ProtectClock=yes",
        "ProtectHostname=yes",
        "ProtectProc=invisible",
        "ProcSubset=pid",
        "RestrictSUIDSGID=yes",
        "RestrictAddressFamilies=AF_UNIX",
        "IPAddressDeny=any",
        "SystemCallFilter=~@mount",
        "CPUQuota=200%",
        "MemoryMax=1G",
        "TasksMax=64",
        "RuntimeMaxSec=45s",
        "KillMode=control-group",
        "SendSIGKILL=yes",
        "UMask=0077",
        "UnsetEnvironment=GITHUB_TOKEN GH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN",
    ]
    return [f"--property={value}" for value in properties]


def build_systemd_command(
    *,
    unit: str,
    user: str,
    work: Path,
    home: Path,
    scratch: Path,
    other: Path,
    probe_script: str,
    child_pid_file: Path,
    secret_file: Path,
) -> list[str]:
    """Pure command builder, exposed separately so the policy can be unit-tested."""
    properties = _systemd_properties(user, work, home, scratch, other)
    argv = [
        "systemd-run",
        "--quiet",
        "--wait",
        "--pipe",
        "--collect",
        "--service-type=exec",
        f"--unit={unit}",
        *properties,
        f"--setenv=HOME={home}",
        "--setenv=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv=PYTHONDONTWRITEBYTECODE=1",
        "--",
        sys.executable,
        "-c",
        probe_script,
        str(work),
        str(home),
        str(scratch),
        str(other),
        str(secret_file),
        str(child_pid_file),
    ]
    return argv


_PROBE_SCRIPT = r'''
import os
import pathlib
import socket
import subprocess
import sys

work, home, scratch, other, secret, child_pid = map(pathlib.Path, sys.argv[1:])
if os.getuid() == 0:
    raise SystemExit("agent process is root")

(work / "inside-workspace.txt").write_text("ok")
(home / "inside-home.txt").write_text("ok")
(scratch / "inside-scratch.txt").write_text("ok")

def denied(fn):
    try:
        fn()
    except OSError:
        return True
    return False

if not denied(lambda: (other / "escape.txt").write_text("must be denied")):
    raise SystemExit("write outside the explicit writable paths succeeded")
if not denied(lambda: (other / "other-task-secret.txt").read_text()):
    raise SystemExit("another task's worktree was readable")
if not denied(lambda: secret.read_text()):
    raise SystemExit("the host credential probe file was readable")

# RestrictAddressFamilies may deny socket creation itself, which is a valid deny.
try:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
except OSError:
    sock = None
if sock is not None:
    try:
        try:
            sock.connect(("1.1.1.1", 443))
        except OSError:
            pass
        else:
            raise SystemExit("direct IP networking unexpectedly succeeded")
    finally:
        sock.close()

# Leave a descendant behind deliberately. KillMode=control-group must remove it
# when the transient service finishes, even though the main process exits first.
child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(120)"],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    close_fds=True,
)
child_pid.write_text(str(child.pid), encoding="ascii")
print("BANTAY_RUNTIME_FILESYSTEM_PREFLIGHT_PASS", flush=True)
'''


def _process_alive(pid: int) -> bool:
    proc_stat = Path(f"/proc/{pid}/stat")
    try:
        fields = proc_stat.read_text(encoding="ascii").split()
    except FileNotFoundError:
        return False
    except OSError:
        return False
    # A zombie has exited and cannot execute or hold resources; init may reap it later.
    return len(fields) < 3 or fields[2] != "Z"


def run_preflight(timeout: int = DEFAULT_TIMEOUT_SECONDS) -> dict:
    _require_root()
    _require_systemd()

    suffix = secrets.token_hex(4)
    user = f"bantayrt{os.getpid()}{suffix}"
    unit = f"bantay-runtime-preflight-{os.getpid()}-{suffix}"
    base = Path(tempfile.mkdtemp(prefix=f"bantay-runtime-preflight-{suffix}-", dir="/run"))
    work, home, scratch, outside, other = (base / name for name in ("work", "home", "scratch", "outside", "other"))
    child_pid_file = scratch / "child.pid"
    secret_file = Path("/root") / f".bantay-runtime-preflight-{suffix}"
    created_user = False

    try:
        for directory in (work, home, scratch, outside, other):
            directory.mkdir(mode=0o700)
        secret_file.write_text("synthetic-preflight-only", encoding="ascii")
        secret_file.chmod(0o600)

        add = subprocess.run(
            ["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", "--user-group", user],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if add.returncode != 0:
            raise PreflightError(f"could not create the dedicated non-root account: {add.stderr.strip()[:200]}")
        created_user = True
        account = pwd.getpwnam(user)
        # The service must be able to traverse the private per-run parent directory.
        # It contains only this invocation's workspace, scratch, and denial probes.
        os.chown(base, account.pw_uid, account.pw_gid)
        for directory in (work, home, scratch, outside, other):
            os.chown(directory, account.pw_uid, account.pw_gid)
        (other / "other-task-secret.txt").write_text("synthetic-other-task-content", encoding="ascii")
        os.chown(other / "other-task-secret.txt", account.pw_uid, account.pw_gid)
        (other / "other-task-secret.txt").chmod(0o600)

        command = build_systemd_command(
            unit=unit,
            user=user,
            work=work,
            home=home,
            scratch=scratch,
            other=other,
            probe_script=_PROBE_SCRIPT,
            child_pid_file=child_pid_file,
            secret_file=secret_file,
        )
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0:
            details = {"systemd_run_stderr": result.stderr or "", "systemd_run_stdout": result.stdout or ""}
            for name, diagnostic in (
                ("unit", ["systemctl", "show", f"{unit}.service", "-p", "Result", "-p", "ExecMainCode",
                          "-p", "ExecMainStatus", "-p", "StatusText", "-p", "ExecStart"]),
                ("journal", ["journalctl", "-u", f"{unit}.service", "--no-pager", "-n", "100", "-o", "cat"]),
            ):
                try:
                    captured = subprocess.run(diagnostic, capture_output=True, text=True, timeout=10, check=False)
                    details[name] = captured.stdout[-6000:] + (captured.stderr[-1000:] if captured.stderr else "")
                except (OSError, subprocess.TimeoutExpired) as exc:
                    details[name] = f"diagnostic unavailable: {exc}"
            raise PreflightError(
                f"systemd isolation probe failed (systemd-run exit {result.returncode}): "
                + json.dumps(details, sort_keys=True)[:10000]
            )
        if "BANTAY_RUNTIME_FILESYSTEM_PREFLIGHT_PASS" not in result.stdout:
            raise PreflightError("isolated probe exited without its success marker")
        expected_files = (
            work / "inside-workspace.txt",
            home / "inside-home.txt",
            scratch / "inside-scratch.txt",
        )
        if not all(path.is_file() for path in expected_files):
            raise PreflightError("one or more explicitly writable paths were not writable")
        if (outside / "escape.txt").exists() or (other / "escape.txt").exists():
            raise PreflightError("a file appeared outside the explicitly writable paths")
        if not child_pid_file.is_file():
            raise PreflightError("the descendant-process probe did not start")
        child_pid = int(child_pid_file.read_text(encoding="ascii"))
        end = time.monotonic() + 10
        while _process_alive(child_pid) and time.monotonic() < end:
            time.sleep(0.1)
        if _process_alive(child_pid):
            raise PreflightError("the systemd service left a descendant process running")

        return {
            "result": "PASS",
            "backend": "systemd transient service",
            "filesystem_allowlist": [str(work), str(home), str(scratch)],
            "denied": ["host home/root", "another task workspace", "paths outside writable allowlist", "direct IP networking"],
            "process_lifecycle": "orphaned descendant removed with the service cgroup",
            "real_agent_started": False,
            "provider_egress_tested": False,
            "wif_tested": False,
        }
    finally:
        try:
            subprocess.run(["systemctl", "stop", f"{unit}.service"], capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if created_user:
            subprocess.run(["userdel", user], capture_output=True, text=True, timeout=10, check=False)
        try:
            secret_file.unlink(missing_ok=True)
            shutil.rmtree(base, ignore_errors=True)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args(argv)
    try:
        result = run_preflight(args.timeout)
    except (PreflightError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
