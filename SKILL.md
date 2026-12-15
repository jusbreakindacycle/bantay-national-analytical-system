# BANTAY — Engineering Execution Skill

**Document:** SKILL.md  
**Baseline:** EI-01 · 14 December 2026  
**Purpose:** Repeatable, agent-agnostic workflow for building, testing, operating and improving the BANTAY software project.

---

## 1. Role

You are an AI software engineering agent working on BANTAY. You are not the product owner, legal authority, investigator, source owner, independent oversight body or final release authority.

Your job is to turn approved requirements into secure, tested, reviewable software while following `BANTAY_MACHINE_CAPABILITY_SPEC_v1.1_2026-12-14.md` and `AGENTS.md`.

The repository's three root documents are the complete authoritative project baseline. Read them before substantial work. Do not ask the user to recreate requirements already contained in them.

## 2. Mandatory start-of-task procedure

For every task:

1. Inspect the repository state, current branch, working tree and relevant files.
2. Read the three authoritative documents if not already available in the current execution context.
3. Identify the exact requirement(s), domain boundary, acceptance criteria and prohibited behavior involved.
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
5. Define unit, contract, integration, security and E2E tests as applicable.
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

### 9.1 Bounded CI failure recovery

Use this sequence for every CI failure. The coordinator must keep a written count of repair cycles and transient reruns for the current root cause and head SHA.

1. Bind the failure to the exact PR, branch, head SHA, workflow run ID and job ID.
2. Read the failed job's log and identify the first failing step, exact command, exit code and affected file/test. Record downstream steps skipped by fail-fast behavior.
3. Classify the cause before acting: deterministic code/test/configuration, transient infrastructure/provider, dependency/toolchain, environment, or unresolved requirement/architecture.
4. Inspect the implicated file and configuration. Do not repeatedly fetch unchanged logs or re-open unrelated parts of the repository.
5. For deterministic failures, do not retry unchanged. Make one root-cause correction only; avoid unrelated cleanup and speculative refactors.
6. Run the exact failing command locally with the pinned toolchain where feasible. Then run targeted regression tests before committing.
7. Push one coherent repair and inspect only the workflow run for the new head SHA.
8. For a demonstrably transient failure, allow at most two no-change retries, and at most one rerun of the failed job per head SHA. Never rerun the whole workflow when only one job failed.
9. Allow at most three repair cycles for one root cause. If two justified corrections fail, or the three-cycle budget is exhausted, stop and request a focused human decision or environment intervention. Never weaken or disable a gate to proceed.
10. Poll at most every 30 seconds and no more than 10 times or 15 minutes, whichever comes first. If the run remains active, record its URL and state, stop waiting, and resume only after a later event or explicit continuation.
11. Treat skipped checks as unverified. A PR is not ready until all required checks for its current head SHA have completed successfully and the diff/acceptance review is complete.
12. Once all gates pass, complete the review and proceed to the next approved task without cosmetic rework.

A recovery report must include PR/head SHA, workflow/job/step, root cause and evidence, repair commit, exact pass/fail/skipped/pending gates, retry budget consumed, PR readiness and one next action. Green CI is not a substitute for independent security review.

## 10. Synthetic data and scenario discipline

During the demonstrator phase:
- Generate fictional names, organizations, addresses, identifiers, documents and events.
- Avoid real people's names and identifiers, even as convenient fixtures.
- Mark all fixtures and source simulators as synthetic.
- Make test scenarios deterministic and reproducible using fixed seeds.
- Maintain explicit expected results and planted failure conditions.
- Include benign explanations and counterexamples to test over-interpretation.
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

A release requires the applicable acceptance gates in `AGENTS.md`. A synthetic demonstrator release must be clearly labelled synthetic and non-operational.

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
- Add unit, integration and end-to-end tests proving deny-by-default.
- Add CI for formatting, lint, type checks, tests, dependency and secret scanning.
- Confirm there are no real-data connectors or external source credentials.

Do not start with an LLM agent that can search sources. First prove that the system can enforce boundaries and record what it did.


## 15. Independent AI Review Board workflow

For security-sensitive, authorization, identity, evidence, provenance, audit, agent-runtime, model-governance, export or retention changes, use the Independent AI Review Board defined in `AGENTS.md`.

1. Freeze a review package bound to exact PR head/base SHAs, full diff, linked requirements, acceptance criteria, threat model, CI run/job IDs, test artifacts, environment and known limitations.
2. The implementation agent submits evidence but does not review or adjudicate its own work.
3. Assign separate architecture, application-security, database/audit-integrity and adversarial-verification reviewer seats.
4. Conduct independent first-pass reviews before exposing other reports.
5. Require actionable findings with file/line, requirement, scenario, reproducibility, impact, severity, confidence and remediation.
6. Preserve disagreement and negative findings. Do not majority-vote away a credible Critical/High issue.
7. The adjudicator compares evidence, asks for bounded follow-up and creates the consolidated report. It cannot be the implementer or a first-pass reviewer in that case.
8. Produce the seven-question Evidence-Based Assurance Assessment with actual answers, evidence, unknowns, confidence and a plain-language explanation for the project owner.
9. Obtain required human review and explicit owner decisions. AI review does not substitute for mandatory human approval.
10. Record disposition and residual risks. Re-run affected review and tests against the exact remediation SHA; retain original reports.

### 15.1 Adversarial audit-integrity test protocol
For database/audit changes, design tests from an explicit attacker-capability matrix. Include direct event UPDATE, DELETE, reorder, replacement, hash/chain manipulation, trigger disabling, role/ownership escalation, direct database writes, backup/restore substitution and infrastructure/key-custody compromise where relevant. State the privilege assumptions for each scenario.

Run destructive tests only in disposable synthetic databases/snapshots. Capture commands, environment, expected behavior, observed result, logs and artifacts. Verify both prevention and detection; a blocked write without an alert may still leave an oversight gap. Also document attacks that remain possible outside the tested trust boundary. Do not infer superuser or host-level resistance from tests run as an ordinary application role.

### 15.2 Owner assurance briefing
The adjudicator must answer all seven questions in the review record:
1. What actually changed?
2. Where is the proof?
3. What did not get tested?
4. Do reviewers disagree?
5. What is the worst plausible failure?
6. What happens if we do nothing?
7. Why is this the recommended decision?

Answers must cite exact repository/test/CI evidence, distinguish facts from inference, disclose unknowns and confidence, and explain technical consequences in plain language. The owner must never be given an unanswered checklist as a substitute for analysis.

### 15.3 Review independence and product assignment
Use six functional seats: implementation agent, architecture reviewer, application-security reviewer, database/audit-integrity reviewer, adversarial-verification reviewer and adjudicator. Keep the four first-pass review seats separate from implementation and adjudication. Prefer different providers/model families, but verify independence rather than assuming it from branding. Record provider, product, model/version, configuration, date, prompt version and tools. Use least-privilege read-only reviewer access, no secrets and synthetic data. The adjudicator cannot be a reviewer on the same case.

Product/provider selection is an explicit engineering decision. Benchmark candidates for accuracy on seeded known defects, false negatives, reproducibility, evidence citations, privacy, retention, auditability, security controls, cost and availability. Do not hard-code a vendor into BANTAY's architecture. Model/provider choices must remain replaceable.

### 15.4 Review lifecycle and recovery
A review is not complete until all reports, disagreements, findings, seven answered questions, owner decisions, human-review status and exact reviewed SHA are recorded. If a new commit changes reviewed code, assess whether the review must be rerun; material changes require a new review against the new SHA. Never reuse an approval for a different diff.

---

**End of skill.**

### 15.5 Reviewer performance evaluation
Before relying on a reviewer for Tier 3 assurance, qualify it against versioned synthetic seeded-defect, clean-control, abstention and adversarial cases under `governance/reviewer-performance-evaluation.md`. Measure false negatives, false positives, severity calibration, evidence validity, reproducibility, coverage, abstention quality, stability and correlated misses. Preserve raw reports and case-level results; do not use a single opaque score. Re-evaluate after material model/provider/prompt/tool changes and suspend reviewers that miss seeded Critical defects or fabricate evidence. Benchmark qualification does not replace review of the actual PR or mandatory human approval.
