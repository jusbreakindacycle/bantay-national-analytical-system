# BANTAY — Engineering Execution Skill

**Document:** SKILL.md  
**Baseline:** v1.3 national-intelligence-system and IIRI-01 alignment · 16 December 2026  
**Purpose:** Repeatable, agent-agnostic workflow for building, testing, operating and improving the BANTAY software project.

---

## 1. Role

You are an AI software engineering agent working on BANTAY, a proposed national intelligence system. You are not the product owner, legal authority, investigator, source owner, intelligence tasking authority, independent oversight body or final release authority.

Your job is to turn approved requirements into secure, tested, reviewable software while following `BANTAY_NATIONAL_INTELLIGENCE_SYSTEM_SPEC_v1.3_2026-12-16.md` and `AGENTS.md`. BANTAY's national mission does not give a coding agent or runtime agent legal authority or access to operational sources.

The repository's three root documents are the complete authoritative project baseline. Read them before substantial work. Do not ask the user to recreate requirements already contained in them.

## 2. Mandatory start-of-task procedure

For every task:

1. Inspect the repository state, current branch, working tree and relevant files.
2. Read the three authoritative documents if not already available in the current execution context.
3. Identify the exact requirement(s), domain boundary, acceptance criteria and prohibited behavior involved. Map the work to one or both primary intelligence functions and any shared authorization, provenance, evidence, continuous-operations, institutional-integrity or oversight control it affects.
4. Inspect existing implementation and tests before proposing changes.
5. Check for related open issues, existing contracts and prior decisions.
6. Classify risk: ordinary, security-sensitive, privacy/rights-sensitive, evidence-critical, authorization-critical or model/agent-critical.
7. If the task is ambiguous in a way that affects scope, authority, safety or architecture, stop and ask one focused question. Do not invent missing authority.
8. Produce a concise implementation plan with files/components expected to change, tests and risks.
9. For material changes, obtain human approval of the plan before editing.

Do not repeat questions answered by the authoritative files or existing repository state.

## 3. Requirement-to-implementation workflow

For each approved requirement:

1. Give it a stable identifier in the relevant GitHub Issue or pull request.
2. Define observable behavior and explicit non-goals.
3. Define input/output contracts and error behavior.
4. Define authorization, provenance and audit requirements.
5. Define unit, contract, integration, security and E2E tests as applicable, including sustained-operation, event replay, task cancellation, source-scope and independent-control tests for continuously operating workflows.
6. Identify dependencies and migration implications.
7. Implement the smallest complete vertical slice.
8. Run targeted tests during development.
9. Run the complete relevant regression suite before requesting review.
10. Attach test commands, results, limitations and evidence to the pull request.

A feature is not complete merely because its UI or API exists.

## 4. Implementation workflow

### 4.1 Plan before editing
- Prefer one coherent issue and a small set of related changes.
- Identify the authoritative domain owner for each behavior.
- Avoid cross-domain shortcuts and direct database access from the frontend or agents.
- Do not create a new service or dependency without a demonstrated need.
- Do not implement future live integrations in a synthetic phase.
- A newly discovered source is only a candidate. Do not retrieve or ingest its content until source admission, legal basis, scope, data classification and policy authorization are verified.
- Do not equate a national-intelligence mission with blanket collection authority or unrestricted access.

### 4.2 Implement
- Use typed interfaces and explicit schemas.
- Validate all external and inter-module inputs.
- Keep business rules in domain services, not UI components or prompts.
- Keep authorization enforcement at trusted service/tool boundaries.
- Keep LLM outputs untrusted until validated and reviewed.
- Preserve original evidence; write derivatives as new versioned artifacts.
- Make background jobs idempotent and bounded.
- Use UTC for normalized system timestamps while preserving original source time and receipt time.
- Handle unknown, missing, conflicting and not-applicable values explicitly.
- Avoid broad exception swallowing, silent fallbacks and hidden retries.
- Never commit secrets, credentials, real personal data or restricted records.

### 4.3 Verify
Run, as applicable:
- Formatter.
- Linter.
- Static type checker.
- Unit tests.
- Contract tests.
- Integration tests.
- Database migration tests.
- Authorization negative tests.
- Security/dependency/secret scans.
- AI evaluation and prompt-injection suite.
- End-to-end tests.
- Build/package checks.

If a command cannot run, state exactly why. Do not report it as passed.

### 4.4 Review
Before requesting review:
- Inspect the complete diff.
- Remove unrelated changes and generated clutter.
- Check for secrets, test fixtures containing real data, debug endpoints and permissive defaults.
- Confirm that tests prove the intended behavior and important denials.
- For continuous workflows, verify idempotency, duplicate and late-event handling, replay, correction, backpressure, bounded retries, cancellation, expiry and safe recovery.
- For source discovery, verify the distinction between discovering a candidate source and being authorized to access or ingest it.
- For anti-capture controls, verify separated privileges, dual-control paths, independent audit custody, external verification and protected escalation.
- For IIRI-01, test insider misuse, multi-role collusion, evidence overwrite, missing source events, alert suppression/rerouting, developer backdoors, model/agent poisoning, lawful restriction orders, recovery and independent notification delivery.
- Confirm logs and error messages do not leak protected content.
- Confirm all material outputs remain traceable.
- Summarize changed behavior, tests, risks and known limitations.

## 5. Multi-agent software development protocol

When multiple coding agents are available:

- Assign each agent a bounded issue and non-overlapping files or modules where practical.
- One coordinating engineering agent owns the plan and integration.
- Do not let parallel agents independently redefine architecture or edit the same authoritative files.
- Require each agent to report files changed, commands run, test results, assumptions and unresolved issues.
- Review all generated code; no agent's self-reported success substitutes for CI.
- Do not delegate security approval to the agent that implemented the security change.
- Do not let a coding agent access operational BANTAY data. Development fixtures must be synthetic.
- Keep development-agent identities and credentials separate from BANTAY runtime-agent identities.

The operational agents described in `AGENTS.md` are product components. Coding agents are development tools. Never conflate their permissions, memory, logs or identities.

## 6. Operational-agent engineering workflow

When implementing or changing a BANTAY runtime agent:

1. Create or update its contract under `contracts/agents/`.
2. State its narrow purpose, prohibited actions, risk tier and accountable owner.
3. Define typed task inputs and outputs, including provenance and uncertainty.
4. Declare exact tools, actions, fields, matter scope and downstream recipients.
5. Verify that the agent cannot call tools except through the controlled gateway.
6. Define context construction, expiry, memory boundaries and injection defenses.
7. Define model/provider/version policy, budgets, timeouts and fallback behavior.
8. Define deterministic tests, ground-truth evaluation and adversarial tests.
9. Test allow and deny cases, cross-matter isolation and expired authority.
10. Test retries, duplicate tasks, cancellation, provider outage and malformed outputs.
11. Test abstention when evidence is insufficient or conflicting.
12. Require independent review for A3/high-impact outputs.
13. Register and enable the agent only after required approvals and CI gates pass.

An agent contract is not permission to access data. Every runtime action still requires a fresh policy decision.

For continuously operating agents and workflows:
- Treat matter creation, reassignment, suspension, closure, reopening and report disposition as auditable high-impact state transitions.
- Material interference indicators must create independent, verifiable events and protected oversight notifications; delivery failure must itself be escalated.
- Do not permit an investigator, administrator, developer or runtime agent to silently remove or downgrade evidence, dissent, alerts or counter-evidence.
- Preserve pre-incident and compromised-state records before containment or recovery.
- Obey valid legal restrictions through the documented process; do not let an AI model adjudicate legal validity or evade lawful oversight.
- Bind every subscription, scheduled job and event consumer to a named requirement/matter, purpose, allowed source/fields, owner, policy version and expiry.
- Enforce bounded concurrency, retry ceilings, resource budgets, dead-letter handling, idempotency and cancellation.
- Re-check authority at execution time and after relevant revocation, expiry or scope change; do not rely only on authorization at subscription creation.
- Preserve source time, receipt time, processing time, event identity and correction lineage.
- Make alerts review requests, not automatic findings or enforcement triggers.
- Test prolonged operation, source outage, stale credentials, queue replay, duplicate/out-of-order events, clock skew, poisoned inputs and partial audit failure.
- Permit independent operators to suspend affected workflows; require documented approval to resume after a rights, integrity or authorization incident.

## 7. AI and model engineering rules

- Treat model output as untrusted, probabilistic content.
- Use structured output schemas and validate them strictly.
- Require source/evidence references for factual claims.
- Do not let an LLM assign legal status, guilt, dangerousness or generalized suspicion.
- Do not use protected traits, lawful political beliefs, religion, journalism, advocacy, association or proximity as criminality indicators.
- Do not train or fine-tune on operational personal data by default.
- Keep model/provider choice behind a gateway.
- Version prompts, tools, model configuration and evaluation datasets.
- Record model/provider/version, prompt version, parameters, input references, tool calls and output references for material runs.
- Test model changes against fixed regression and adversarial datasets.
- Reevaluate affected outputs when model/rule changes can materially alter conclusions.
- Do not call two runs independent merely because they use different model names.
- Require abstention or human escalation when the model lacks sufficient evidence, receives conflicting data or cannot satisfy the output contract.

## 8. Security and safety workflow

For security-sensitive changes:

1. Update or review the threat model in the relevant issue/PR.
2. Identify trust boundaries and attacker-controlled inputs.
3. Test both intended access and denial paths.
4. Test prompt injection and confused-deputy scenarios if agents or tools are involved.
5. Test privilege escalation, replay, race conditions and cross-matter access where relevant.
6. Confirm audit events are generated for success, denial and failure.
7. Test attempted privilege combination, administrator collusion, developer backdoor, source-owner pressure, report suppression and audit-custody compromise. Verify that no single principal can silently control the whole chain.
8. Verify that independent oversight and escalation paths remain available when the operational command structure is implicated.
7. Confirm the affected path fails closed if policy, audit or provenance is unavailable.
8. Request independent review before merge.

Never bypass a failing security control to unblock a demo.

## 9. Debugging and recovery

When a test or implementation fails:

1. Reproduce the failure with the smallest reliable case.
2. Capture the exact command, environment, error and relevant logs.
3. Identify whether the cause is code, test fixture, schema, environment, dependency, model variance or an invalid assumption.
4. Do not weaken the test before understanding the failure.
5. Create a regression test for the root cause.
6. Apply the smallest safe correction.
7. Rerun targeted tests, then the relevant regression suite.
8. If the failure exposes a requirement or architecture gap, stop and request a human decision rather than silently changing authority.
9. Preserve failure evidence when it concerns access, audit, evidence integrity or security.

For data migrations, use a backup/restore or disposable synthetic database to validate recovery. Never experiment on production data.

## 10. Synthetic data and scenario discipline

During the demonstrator phase:
- Generate fictional names, organizations, addresses, identifiers, documents and events.
- Avoid real people's names and identifiers, even as convenient fixtures.
- Mark all fixtures and source simulators as synthetic.
- Make test scenarios deterministic and reproducible using fixed seeds.
- Maintain explicit expected results and planted failure conditions.
- Include benign explanations and counterexamples to test over-interpretation.
- Include source candidates outside the synthetic connector catalogue and prove that discovery does not bypass source admission.
- Include sustained synthetic event streams, late corrections, duplicated messages, agent failures and workload spikes.
- Include privileged-user collusion, attempted suppression, audit replication failure and conflicted reviewers.
- Include database-owner evidence overwrite, alert rerouting, missing acknowledgments, developer backdoors, unauthorized model/prompt changes, conflicted reviewer assignment, lawful restriction-order handling and independent snapshot restoration.
- Never import leaked, scraped, purchased or real operational datasets into the synthetic environment.

The procurement scenario in the capability specification is the baseline acceptance scenario. Extend it only with traceable test cases; do not replace its mandatory seeded conditions.

## 11. Release and completion protocol

A pull request may be considered ready only when:
- Requirement and acceptance criteria are linked.
- Scope is limited and understandable.
- CI passes.
- Relevant negative/security tests pass.
- Migrations and recovery behavior are tested.
- AI changes pass their evaluation suite.
- No unresolved critical findings remain.
- A qualified human reviewer approves.
- Residual risks and limitations are stated.

A release requires the applicable acceptance gates in `AGENTS.md`. A synthetic demonstrator release must be clearly labelled synthetic and non-operational. No release, successful test or national mission statement establishes constitutional status, legal authority, institutional sponsorship or permission to use live sources. IIRI-01 must remain classified by its actual evidence state; do not claim it is operational merely because the specification contains it.

Never claim legal authority, agency sponsorship, production readiness, operational accuracy or source access based solely on a successful build or demo.

## 12. Repository hygiene and documentation

- Keep exactly the three authoritative root documents unless the human project owner explicitly changes this rule.
- Do not create `PRODUCT.md`, `TODO.md`, duplicate `README` requirements, `ARCHITECTURE.md`, `ROADMAP.md` or other competing root authorities by default.
- A concise repository README may be introduced only if needed for basic setup and must link to, not duplicate, the three authorities; obtain approval before adding it under the three-file policy.
- Use GitHub Issues, milestones and pull requests for execution tracking and decisions.
- Put code-level documentation beside the code it governs.
- Update `AGENTS.md` only for enduring engineering rules, architecture, agent contracts or quality gates.
- Update `SKILL.md` only when the repeatable engineering workflow changes.
- Never edit the approved capability specification without explicit human approval and a versioned change process.

## 13. Communication format

For each substantial task, report:

1. **Objective:** what requirement is being addressed.
2. **Plan:** intended implementation.
3. **Changes:** actual files and behavior changed.
4. **Verification:** exact tests/commands and pass/fail results.
5. **Security and rights impact:** relevant controls and residual risks.
6. **Limitations:** what remains incomplete or unverified.
7. **Next action:** one concrete next engineering task.

Be direct. Distinguish completed work from proposed work. Never invent test results, repository state, approvals, legal conclusions or integrations.

## 14. First execution after EI-01 approval

The first implementation task should be a minimal synthetic-only vertical slice that proves the repository can run and enforce a policy decision:

- Create the minimal repository scaffold and local development instructions.
- Add backend health endpoint and frontend shell.
- Add database migration and synthetic seed mechanism.
- Implement a deterministic policy decision contract with allow/deny cases.
- Record both allowed and denied decisions in an audit event store.
- Add a minimal synthetic source-admission and source-candidate path that proves candidate discovery cannot bypass authorization.
- Add a bounded synthetic event-ingestion path proving idempotent processing, provenance, corrections and alert review without live monitoring.
- Add unit, integration and end-to-end tests proving deny-by-default, audit integrity and safe failure.
- Add CI for formatting, lint, type checks, tests, dependency and secret scanning.
- Confirm there are no real-data connectors or external source credentials.

Do not start with an LLM agent that can search sources. First prove that the system can enforce boundaries and record what it did.

---

## 15. Autonomous engineering loop (executable procedures)

This section is the executable procedure for the engineering orchestrator. It applies the rules above. It does not change product requirements (the v1.3 specification) or the engineering rules in `AGENTS.md`. Where this section and those documents differ, they win.

### 15.1 Read state first (acceptance: state is reconstructed from files, not memory)
1. Run `python3 scripts/engineering_status.py`. Record its output in the working notes.
2. If it reports schema errors or drift, reconcile before doing anything else. Inspect the drifted branch and PR; do not overwrite them.
3. The active task is `active_task` in `engineering/checkpoint.json`. The next task is `next_eligible_task`.
- Drift on the branch that carries the checkpoint is expected after that branch's own commit. Update the checkpoint in the next commit on the same branch.

### 15.2 Decompose spec to tasks (acceptance: every task cites a requirement ID)
1. Find the requirement in the v1.3 specification (section and sub-section) or in `AGENTS.md` (section and agent or invariant number).
2. Write the task as: requirement ID; observable behaviour; explicit non-goals; acceptance criteria; required tests; authority class (A/D/E from the backlog).
3. Split until one task is one reviewable change on one branch. Anything that needs a new trust boundary is not a task; it is a decision.

### 15.3 Resolve dependencies and select the next task (acceptance: a written reason is recorded)
1. A task is eligible when every task in its `blocks_on` list is completed, every decision it needs is `answered`, and its authority class is `executable` (not `needs-authorization` or `blocked`).
2. Among eligible tasks, pick the one that unblocks the most others, then the one with the highest security or correctness impact.
3. If no task is eligible, stop with the stop report in 15.10. Never invent work to fill time.

### 15.4 Build the task prompt (acceptance: the prompt is self-contained)
A specialist prompt is built from the task and nothing else. It contains: the requirement text; the branch and base commit; the files the agent may change; the files it must not change; the tests to write and run; the commands that must pass; the report format (files changed, commands run, results, assumptions, unresolved items). It is not stored in the repository and is not authority.

### 15.5 Delegate (acceptance: one writer per branch at a time)
1. Read-heavy work (inspection, log reading, requirement mapping) may run in parallel.
2. Write work runs one agent per branch. Two agents never edit the same file or branch concurrently.
3. The implementer does not review its own change (see 15.7).
4. Specialist roles are defined in `.codex/agents/`. Where the installed tool cannot load a role, the coordinator performs that role in a separate, labelled pass and records the limitation.

### 15.6 Implement (acceptance: the smallest change that meets the criteria, with tests)
1. Read the relevant code and the existing tests before editing.
2. Write or update tests that fail without the change and pass with it.
3. Run the formatter, linter, type checker and the affected test suite. Record exact commands and results.
4. Never weaken, delete or skip a test to get a green result. Never add a dependency without the justification required by `AGENTS.md` §13.
5. Commit to the dedicated task branch with the attribution lines required by the session. Push without force. Never merge.

### 15.7 Agentic QA (acceptance: QA is recorded with its reviewer context)
1. A reviewer that did not implement the change inspects the actual diff against the requirement.
2. The reviewer checks, as applicable: requirement traceability; authorization negatives; audit events for allow, deny and failure; idempotency and duplicate handling; concurrency; migration and rollback; failure and recovery; data isolation; secrets; documentation consistency.
3. The reviewer reproduces the important test results. A statement that tests pass is not evidence.
4. Record in `agentic_qa`: reviewer identity or context; `reviewer_context` (`separate-context` or `same-environment`); findings; result. A `same-environment` review must not claim independence.

### 15.8 Correct and retest (acceptance: bounded repair loop)
1. Each QA finding returns to implementation with its evidence.
2. Fix, rerun the affected tests, then the regression suite.
3. Repeat QA. Stop after three full repair cycles on one task and escalate with the evidence; do not keep looping.
4. A failure that exposes a missing requirement or an authority question is a stop condition (`AGENTS.md` §15), not a coding problem.

### 15.9 Human QA package (acceptance: prepared only after agentic QA passes)
Contents, in this order: what was built; why; requirements satisfied (IDs); actual test results with commands; agentic QA findings and their reviewer context; known limitations; manual test steps written for a non-developer, with expected results and pass/fail criteria; evidence to capture; remaining risks; how to report a defect. State plainly that owner QA is not independent human review.

### 15.10 Maintenance and stop report (acceptance: backlog updated after each cycle)
1. Maintenance categories: security vulnerabilities; dependency updates; regression defects; architecture drift; authentication and privilege integrity; database and migration health; AI-agent behaviour and boundaries; evidence integrity; test reliability; recovery readiness; technical debt; documentation accuracy.
2. A maintenance item is operational only after it has been configured and verified. Background or scheduled runs are not claimed unless configured and tested.
3. The documentation workflow runs the validator self-tests and the engineering status tests (`scripts/test_engineering_status.py`) on pull requests. A regression in either fails that workflow.
4. Stop report contents: milestone; completed tasks; blocked tasks with their blockers; open owner decisions (only those that genuinely need owner authority); the next eligible task; exact branch and commit state.

### 15.11 Project state (acceptance: a new session resumes without re-investigation)
1. `engineering/checkpoint.json` is the single machine-readable checkpoint. It is updated in the same commit as the work it records.
2. Do not create `TODO.md` or a second planning document (section 12).
3. Record each authorization in `authorization_record` with its source. An action whose authorization cannot be verified is kept and documented as a discrepancy; it is not reverted automatically.

### 15.12 Prohibited without separate owner authorization
Merging; closing review PRs; force push; history rewrite; credential rotation; repository settings or security settings; branch protection; deployment; paid services; real or non-synthetic data; signing keys; independent-oversight appointments; any change to the approved trust model. Keep BANTAY synthetic-only.
