# Dedicated agent runtime: implementation design and verification gates

**Status:** implementation in progress. Real-agent execution remains refused. The systemd filesystem/process preflight is implemented in `scripts/agent_runtime_preflight.py` and is scheduled as a fake-only GitHub Actions job. It has not yet passed on a GitHub-hosted runner. Provider egress, the egress broker, Anthropic Workload Identity Federation (WIF), and the real-agent acceptance probe are not implemented or verified.

## 1. Selected runtime substrate

Use a fresh standard GitHub-hosted `ubuntu-24.04` virtual machine for each authorized agent-runtime job.

Reasons:
- The repository is public. GitHub documents standard Linux VM runners for public repositories as free and unlimited, and each standard runner (other than `ubuntu-slim`) is a new VM for the job.
- Do not use `ubuntu-slim`: it runs in a container on a shared VM and does not support some low-level operations needed by this boundary.
- Do not use a persistent self-hosted runner or long-lived VM for the first runtime.
- Do not pull an image from a registry. The existing project environment has already encountered blocked registry access.

The GitHub-hosted VM is the outer ephemeral host boundary. Inside it, the agent runs as a dedicated non-root system account in a transient systemd service with a separate cgroup and filesystem namespace. The host controller remains outside that service.

This is a proposed execution substrate, not a claim that GitHub Actions itself makes an untrusted coding agent safe. The actual systemd restrictions and network policy must pass the runtime probe on the selected runner image.

## 2. Separation of control plane and agent

**Host controller (trusted control plane):**
- Checks out the exact authorized branch and commit using the repository's SHA-256-compatible Git procedure.
- Reads the canonical checkpoint, role definitions, and task scope.
- Creates a fresh task workspace and a separate scratch/home directory.
- Issues no GitHub, SSH, cloud, database, Docker, or repository-write credentials to the agent.
- Owns checkpoint updates, Git commits, branch pushes, and PR changes.
- Reviews the returned diff against the task's exact allow-list before accepting it.

**Agent process (untrusted workload):**
- Runs as a dedicated, non-root, per-run Unix account, with no sudo and no Docker group membership.
- Receives only the task prompt, the task workspace, the temporary home/scratch paths, and the one model identity token path needed by Claude Code.
- Does not receive the host runner home, host Git metadata, GitHub token, SSH agent, Docker socket, or host account credentials.
- Cannot write outside the task workspace, runtime home, and private scratch paths.
- Cannot persist beyond the systemd service cgroup or the lifetime of the ephemeral VM.

The agent never commits, pushes, merges, edits the checkpoint, or writes the human QA record. Those remain host-controller operations.

## 3. Filesystem and process boundary

The implementation target is a transient **system service**, not a user service or a process group.

Required systemd properties include:
- `ProtectSystem=strict`
- `ProtectHome=yes`
- `ReadWritePaths=` listing only the task workspace and private home/scratch directories
- `InaccessiblePaths=` for other task workspaces and host credentials/sockets
- `PrivateTmp=yes`, `PrivateDevices=yes`
- `NoNewPrivileges=yes`, empty capability bounding and ambient capability sets
- `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectControlGroups=yes`, `ProtectProc=invisible`, `ProcSubset=pid`
- `SystemCallFilter=~@mount` so the process cannot undo its file-system namespace with mount operations
- `KillMode=control-group`, a bounded `RuntimeMaxSec`, and resource limits for CPU, memory, and process count

If the host systemd manager cannot apply any mandatory property, the runtime must refuse to start. Do not downgrade to a plain subprocess, a process group, or post-execution diff checks.

The preflight uses a synthetic host credential file, an alternate task directory, a path outside the writable allow-list, an attempted IP socket, and an orphaned child process. It must prove that the file writes/reads and direct IP networking are denied and that the service cgroup removes the child after the service exits.

Systemd file namespace restrictions must be combined with capability restrictions. Unix-domain sockets are not controlled by IP address filters, so host sockets must be separately hidden by filesystem permissions and namespace paths.

## 4. Network design: provider-only egress

The production path is:

`agent network namespace -> host-side broker veth -> broker systemd cgroup -> pinned api.anthropic.com:443 addresses`

The implementation is split into three independently constrained components:

**Agent service**
- Runs in a dedicated network namespace with one point-to-point veth to the host.
- Has no default IPv4 or IPv6 route.
- Its systemd cgroup allows only the host-side broker address.
- The host nftables input policy admits only TCP port 3128 from the agent veth to the broker address. All other input from that veth and all forwarding from it are dropped.

**Broker service**
- Runs as a separate non-root Unix account in a separate systemd transient service and cgroup.
- Has no host home, Docker socket, repository checkout, SSH agent, GitHub credential, or model token.
- Receives a root-owned read-only copy of the broker module from the host controller.
- Its cgroup IP allow-list contains only the provider IP set and the agent veth address required to return tunnel bytes. The pull-request preflight substitutes a loopback fake upstream address. The real mode must use only the pre-resolved provider IPs.
- Accepts HTTPS `CONNECT` only for the exact authority `api.anthropic.com:443`.
- Requires the TLS ClientHello to contain exactly one DNS SNI entry equal to `api.anthropic.com` before it opens an upstream socket.
- Rejects all other hosts, ports, IP-literal targets, duplicate headers, request bodies, malformed handshakes, and unsupported proxy forms.
- Connects to numeric, host-controller-resolved IPs only. It does not perform DNS resolution.
- Uses an opaque TCP tunnel. It does not terminate TLS, install a root CA, disable certificate validation, or inspect application data.
- Logs only source IP, fixed destination, allow/deny reason, byte counts and timestamp. It must never log CONNECT headers, proxy authorization, tokens, prompts or model responses.

**Host controller**
- Resolves the provider hostname outside the agent and broker namespaces and passes the numeric result set into the broker.
- Creates and removes the ephemeral namespace, veth, firewall table, service accounts and systemd units.
- Does not lend its own unrestricted proxy or credentials to the agent or broker.

The fake-only network preflight uses a local loopback fake upstream, a synthetic TLS ClientHello, and a non-root broker service. It verifies that the approved CONNECT/SNI traverses the broker, a disallowed hostname is denied, direct public IP access fails, a second host-side port is unreachable, and the broker unit is separately constrained. It never contacts Anthropic.

If the host cannot enforce any of these policies, the runtime fails closed. The live provider address set, provider-only egress, and real WIF-authenticated connection remain separate gates that have not yet been verified.

## 5. Model authentication: Anthropic Workload Identity Federation

Use GitHub Actions OIDC with Anthropic WIF. Do not store a long-lived Anthropic API key in GitHub Secrets or copy the root user's Claude login file.

The job must:
- Run only from a manual `workflow_dispatch` workflow on the protected default branch.
- Use a GitHub environment named `bantay-runtime` with required human reviewers and branch restrictions.
- Request `id-token: write` only in the one real-agent job. Other jobs have `contents: read` and no OIDC permission.
- Request a GitHub OIDC token with audience `https://api.anthropic.com`, write it to a mode-0600 temporary file, and pass only its path to the isolated service.
- Set `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_ORGANIZATION_ID`, `ANTHROPIC_SERVICE_ACCOUNT_ID`, and `ANTHROPIC_IDENTITY_TOKEN_FILE` for the Claude Code process.
- Ensure `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are unset, because they take precedence over federation.
- Use a dedicated Anthropic service account with only the necessary workspace scope, a short token lifetime (target 600 seconds), and auditable usage attribution.
- Keep the token file and cached short-lived access token inside the ephemeral runtime and remove them at job completion.

The Anthropic Console administrator must create the GitHub Actions federation issuer, service account, and federation rule. Restrict the rule to the exact repository, `repository_owner`, `refs/heads/main`, the exact runtime workflow, and the protected `bantay-runtime` environment subject. Do not use a broad repository wildcard or permit pull-request events.

The runtime workflow must not request OIDC credentials in pull-request CI. Pull-request CI runs only synthetic probes and tests.

## 6. Claude Code sandbox: defense in depth only

Claude Code's Bash sandbox should be enabled with:
- `sandbox.enabled=true`
- `sandbox.failIfUnavailable=true`
- `sandbox.allowUnsandboxedCommands=false`
- strict network allow-list limited to the local broker
- filesystem writes limited to the task workspace and private scratch
- credentials denied to shell subprocesses, with an explicit Read deny rule for the WIF token path
- hooks, MCP servers, plugins, browser/network tools, and other unneeded local integrations disabled

The Claude Code Bash sandbox is **not the security boundary**. Its own documentation states that malicious repository-selected commands can escape it, and built-in Read/Edit/Write tools are not constrained by the Bash sandbox. The outer systemd filesystem and cgroup boundary must restrict those tools as well.

## 7. Acceptance probe before real-agent execution

Every test must run against the exact target runner image and runtime configuration. The preflight and real-provider checks must be separate:

1. A fake implementation can read the assigned task workspace and role prompt.
2. The fake can write within the permitted workspace.
3. A write to an outside path fails at the OS-level mount/permission boundary.
4. The fake cannot read or write another task workspace.
5. The fake cannot read the synthetic host credential file, root home, or runner home.
6. The fake cannot open a direct IP socket or connect to a disallowed destination.
7. The broker allows only `CONNECT api.anthropic.com:443`; a disallowed host and port are refused.
8. The model-provider endpoint is reachable through the broker using TLS verification.
9. Timeout and runner death remove every process in the agent cgroup.
10. Resource limits and output-size caps are enforced.
11. The host controller receives only the files and logs permitted for that task.
12. Missing systemd, namespace, cgroup, firewall, broker, credential, or audit facilities cause a fail-closed refusal.

Then, and only then, a separately approved WIF smoke test may make one bounded model call. The default workflow input is fake-only. The real smoke input is explicit and capped at a small fixed budget. No real project task is run as part of this probe.

## 8. Current implementation state

- Implemented and verified on the GitHub-hosted Ubuntu 24.04 VM at PR #16 head `11bacbfa`: blocker ID integrity; systemd non-root filesystem/process preflight; denied host/other-task paths; no direct IP access; and cgroup descendant cleanup. CI run `50973778102` passed both jobs and ran 235 engineering tests (7 documented skips).
- Implemented in this branch but awaiting verification at the current PR head: pinned-IP CONNECT broker, exact CONNECT authority and TLS SNI enforcement, separate non-root broker systemd unit/cgroup, agent network namespace with no default route, veth and nftables broker-only host ingress, broker cgroup IP allow-list, fake-only TLS tunnel test, and network namespace preflight.
- Not implemented or verified: live provider hostname resolution and public provider IP pinning; real provider egress; Anthropic WIF Console issuer, service account and federation rule; protected GitHub environment; scoped federation token handoff; Claude Code invocation inside the isolated systemd service; and the complete end-to-end acceptance probe.
- PR CI is prohibited from making a real provider connection. Network preflight must use only the local fake upstream.
- Production agent execution remains refused. No real model call has been made.

## 9. Anthropic Console and GitHub configuration required

After the code is reviewed and merged in the existing stack, the owner or an Anthropic Console administrator must:
1. Create a GitHub Actions WIF issuer with issuer URL `https://token.actions.githubusercontent.com` and JWKS discovery.
2. Create a non-human service account with workspace-only developer scope.
3. Create a federation rule with audience `https://api.anthropic.com`, 600-second token lifetime, the exact repository identity, `repository_owner=jusbreakindacycle`, `ref=refs/heads/main`, and the exact workflow claim. Use the `bantay-runtime` environment subject.
4. Configure the GitHub environment `bantay-runtime` with required reviewers and deployment branch restricted to `main`.
5. Add the non-secret WIF identifiers as GitHub Actions variables: organization ID, service account ID, federation rule ID, and workspace ID if the rule needs it.

Never add a long-lived API key. Never paste a token or secret into chat, issue text, PR descriptions, logs, or the repository.

## 10. Owner decisions and costs

- `AUTH-RUNTIME-ISOLATION` remains open until the provider broker and full acceptance probe pass in the target environment.
- The public-repository `ubuntu-24.04` standard VM runner is documented by GitHub as free and unlimited for public repositories. Claude API model use is separately metered and may incur charges. The real smoke call must remain explicit, short, and budget-capped.
- No persistent runner, external VM, Docker image, public data, intelligence source, or operational data is authorized or required for this initial engineering runtime.
- PR #16 is stacked on PR #15. None of PRs #12, #14, #15, or #16 may be merged without the appropriate separate review and merge authorization.

## Official references

- GitHub-hosted runners: https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- Anthropic WIF with GitHub Actions: https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions
- Anthropic WIF reference and credential precedence: https://platform.claude.com/docs/en/manage-claude/wif-reference
- Claude Code Bash sandboxing and its limitations: https://code.claude.com/docs/en/sandboxing
- Claude Code sandbox setup, strict mode, credential denial, and fail-closed setting: https://code.claude.com/docs/en/sandbox-setup
- systemd execution and filesystem namespace controls: https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html
- systemd cgroup and IP address filtering: https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html
