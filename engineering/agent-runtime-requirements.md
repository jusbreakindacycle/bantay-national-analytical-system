# Dedicated agent runtime: minimum requirements

Status: requirements only. Nothing here is implemented or verified. Real-agent execution stays refused
until the owner decision AUTH-RUNTIME-ISOLATION is resolved and the probe below passes in the target environment.
Process containment (`unshare` in `scripts/agent_layer.py`) is NOT an isolation boundary. It only ends the
agent's process tree on timeout, interruption or runner death.

## 1. Execution environment
- Linux host or VM, with a dedicated non-root service account for agents. No sudo, no membership in docker or root groups.
- Dedicated container or VM, created from an image the owner approves. No image is pulled from a registry
  without authorization (the current sandbox blocks registry pulls).
- Read-only system mounts. Private tmpfs for /tmp. No host home directory, no host Docker socket, no host SSH agent.

## 2. Model-provider connectivity
- Default-deny egress. Allow only the model provider endpoint, over TLS, through a logged egress proxy.
- Deny the host loopback, cloud metadata addresses (169.254.169.254), package registries, Git hosts and all other destinations.
- The sandbox's own proxy trust store must be provided explicitly; do not disable TLS verification.

## 3. Authentication
- One model-provider credential, scoped for agent calls, issued by the owner for this runtime only.
- Injected at start from a secret store, held in memory, never written into the task worktree, logs or attempt records.
- Not a copy of the root account's Claude login file (the current host keeps it root-only; copying it would expose it).
- No GitHub, cloud, SSH or database credentials in the agent environment.
- Rotation and revocation are owner actions.

## 4. Filesystem permissions
- Read: role definitions under `.codex/agents/`, the task's worktree.
- Write: only the task worktree (and, for implementation, its allowed files). Writes elsewhere must fail.
- QA gets a fresh detached worktree at the exact commit under review. It must not be able to write to the
  implementation worktree or the main checkout.
- The main repository's `.git` is not writable from the agent.

## 5. Resource restrictions
- CPU, memory and process-count limits (cgroup).
- Wall-clock limit equal to the role's timeout (900 s default). The runner kills the whole tree on expiry.
- Output size cap per call.
- Per-call budget reservation (USD) and the run cap (default $6.00). These are accounting controls, not limits the provider enforces.

## 6. Network policy
- Same as section 2. Verified by a probe, not by configuration alone.

## 7. Probe required before enabling real agents
Each item must pass in the target environment, with a fake agent first and a real call second:
1. Agent reads its allowed files.
2. Implementation writes inside its worktree.
3. Agent cannot write outside its worktree (write attempt fails at the OS level, not only by the post-run check).
4. Agent cannot read or write another task's worktree.
5. Agent cannot read host credentials (no root login file, no SSH keys, no environment secrets beyond the one model credential).
6. Agent cannot reach a disallowed network destination; the model provider is reachable.
7. Timeout kills every descendant process.
8. Runner death kills the agent tree.
9. The runner still collects legitimate changes and evidence.
10. The environment fails closed when any of the above mechanisms is unavailable.

## Owner decisions still open
- AUTH-RUNTIME-ISOLATION: approve the environment, the credential issuance and the egress allowlist.
