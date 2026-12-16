# Reconciliation of Validation Evidence (v1.3 continuation)

Date: 2026-12-16. Scope: resolve the discrepancies and incomplete verification in the previous completion report. Single-model verification by Claude Haiku 5.5 in this session. **Not independent review. Not human review. Not owner approval.**

Constraints observed: the candidate fix was not modified or committed. No branch was merged, rebased, reset, or cherry-picked. No production code or migration was changed. No external service, credential, or subscription was created.

## 1. Branch and commit state (verified against the live remote, `git ls-remote`)

| Branch / ref | Commit | Role in this audit |
|---|---|---|
| `main` | `924d81b` | Documentation only (v1.3 specification, `AGENTS.md`, `SKILL.md`). Contains **no code and no workflow** |
| `feat/ei-02-synthetic-authorization-slice` (PR #2) | `dc7efa3` | Pristine EI-02 code. Source of CI, the migration, and all "unpatched" experiments |
| EI-02 candidate (scratch only, not a branch) | `dc7efa3` + one line `session.flush()` in `backend/src/bantay/authorization/service.py` | Candidate fix under test. **Uncommitted** |
| `chore/ci-recovery-control` (PR #5) | `231141e` | Documentation validator and its CI run |
| `feat/independent-ai-review-board` (PR #6) | `65c680d` (was `887951f` at start of this continuation) | Review records and governance. Stacked on an older base (`1f91cd8`) |
| `feat/ei-03-synthetic-source-registry` (PR #4) | `3a5827d` | Blocked. Not touched |

### Divergence between `main` and the review branches (not merged; decision required)

- `main` (v1.3) rewrote `AGENTS.md` and `SKILL.md`. The PR #6 copies still reference the older Machine Capability Specification v1.1 and the EI-01 baseline.
- `main` has **no** `§15` (CI failure recovery, PR #5) and **no** `§18` (six-seat AI review board, PR #6). Those sections exist only on PR #5 and PR #6.
- `main` has no `.github/` directory. The only CI workflow is on the EI-02 branch.
- Consequence: merging PR #6 or PR #5 into `main` would conflict with the v1.3 root documents. No merge or rebase was performed. This needs an owner decision on how the governance text is carried forward.

## 2. Mapping: experiment → branch and commit used

| Experiment / record | Code under test | Commit | Database |
|---|---|---|---|
| CI run `49458565385` (GitHub Actions) | EI-02 pristine | `dc7efa3` | PostgreSQL **17.12** (Alpine), service container |
| CI-replica runs (this session), pristine | EI-02 pristine (byte-identical to `dc7efa3` for `src`, `migrations`, `tests`) | `dc7efa3` | PostgreSQL **16.15** (Ubuntu), TCP 127.0.0.1:5432 |
| CI-replica runs (this session), candidate | `dc7efa3` + `session.flush()` (scratch) | `dc7efa3` + 1 line | PostgreSQL **16.15** |
| Scratch production-path tests | `tests/test_zz_candidate_validation.py` (scratch, not in repo) | n/a | PostgreSQL 16.15 |
| Earlier `exp2_migrated.py` / `exp2_results.json` | candidate | `dc7efa3` + 1 line | PostgreSQL 16.15 (prior session) |
| Earlier `dba_experiments.py` / `dba_results.json` | reconstructed schema, no app code | n/a | PostgreSQL 16.15 (prior session) |
| Authenticity, signer, completeness, privilege dry-run (this session) | Real `evaluate_policy` and `ledger` from `dc7efa3` / candidate | `dc7efa3` (+ flush where noted) | PostgreSQL 16.15 |

## 3. SQLite test counts, reconciled test by test

Collected with `pytest --collect-only` and run with `-v -rs` and no `DATABASE_URL`.

| Tree | Collected | Passed | Skipped | Skipped tests |
|---|---|---|---|---|
| Pristine `dc7efa3` | 38 | 37 | 1 | `test_postgres_append_only.py::test_postgresql_rejects_mutation_and_deletion_of_decisions_and_audit_events` (requires PostgreSQL URL) |
| Candidate + scratch file | 45 | 37 | 8 | The same 1 original PostgreSQL test, plus the 7 scratch PostgreSQL tests |

**Reconciliation:** The earlier report's "37 passed, 1 skipped" (pristine) and "37 passed, 8 skipped" (candidate) were correct. The earlier phrase "SQLite results are equivalent" was **not** correct: the SQLite run passes on both trees and does not exercise the defect. The SQLite suite is not evidence for PostgreSQL behavior.

## 4. Alembic upgrade, downgrade, upgrade (pipefail, direct exit codes)

Fresh database `bantay_rt2`, pristine migration file (byte-identical to `dc7efa3`), `set -o pipefail`, each `alembic` exit code captured without a pipe.

| Step | Command | Exit | Observed |
|---|---|---|---|
| 1 | `alembic upgrade head` | 0 | Running upgrade → `0001_synthetic_auth` |
| 2 | `alembic downgrade base` | 0 | Public tables remaining: `alembic_version` only. No functions left |
| 3 | `alembic upgrade head` | 0 | 7 tables, 2 triggers (`audit_events_append_only`, `policy_decisions_append_only`), `uq_audit_event_sequence` and `audit_events_policy_decision_id_fkey` present. `alembic current` = `0001_synthetic_auth (head)` |

Earlier round-trip runs used a pipe to `tail`; their exit status was not reliable. This table replaces them.

## 5. PostgreSQL 17 and CI parity

### 5a. Real CI evidence (GitHub Actions, verified via read-only REST API)

- Run `49458565385`, event `pull_request`, head `dc7efa3`, attempt 1. Conclusion: **success** for all three jobs. Backend job id `152249652664`.
- Backend steps, all `success`: checkout (SHA-256), setup-python, install, `alembic upgrade head`, seed, confirm fixtures, `ruff format --check`, `ruff check`, `mypy --strict`, `pytest --cov`, `pip-audit`.
- Image: `postgres:17-alpine`, server **PostgreSQL 17.12 on x86_64-pc-linux-musl** (Alpine).
- Results in the log: `21 files already formatted`; `All checks passed!`; `Success: no issues found in 13 source files`; `38 passed`; `tests/test_postgres_append_only.py .` (**the PostgreSQL test ran and passed, not skipped**); coverage `TOTAL 325 stmts, 19 miss, 94%`; `pip-audit: No known vulnerabilities found`; `bantay-api` skipped by pip-audit (not on PyPI).
- Runner: `ubuntu-26.04`, image `20261129.15`.

**This is genuine PostgreSQL 17 evidence, but only for the pristine tree `dc7efa3`.** It passed with the defect present, which confirms the test gap described earlier. It is not evidence for the candidate.

### 5b. Local CI replica (PostgreSQL 16.15)

The replica runs the workflow's backend steps in order, in a fresh virtualenv, with the same database name, user, password, and port (`bantay`, `bantay`, `127.0.0.1:5432`), `BANTAY_ENV=synthetic`, and a fresh database. Script: `reviews/EI-02/evidence-v1.3/ci-replica/run_ci_replica.sh`. Step logs with exit codes: `ci-replica/run_pristine_pg16/steps.txt` and `ci-replica/run_candidate_pg16/steps.txt`.

| Step (CI order) | Pristine `dc7efa3` exit | Candidate exit |
|---|---|---|
| `python -m pip install -e '.[dev]'` (fresh venv, Python 3.13.18) | 0 | 0 |
| `alembic upgrade head` | 0 | 0 |
| `python -m bantay.synthetic.seed` | 0 | 0 |
| Confirm fixtures (4 actors, 2 records assertions) | 0 (`fixture assertions passed`) | 0 |
| `ruff format --check src tests migrations` | 0 (`21 files already formatted`) | 0 (`21 files already formatted`) |
| `ruff check src tests migrations` | 0 | 0 |
| `mypy src/bantay --strict` | 0 (13 files) | 0 (13 files) |
| `pytest --cov=bantay --cov-report=term-missing` | 0 (**38 passed**) | 0 (**38 passed**) |
| `pip-audit` | 0 (no known vulnerabilities; project skipped) | 0 (same) |

Installed versions in the replica (match the CI log exactly): Python 3.13.18; SQLAlchemy 2.0.59; Alembic 1.20.1; psycopg 3.3.10 (`psycopg-binary` 3.3.10); FastAPI 0.168.1; pytest 9.2.0; pytest-cov 7.1.0; ruff 0.17.7; mypy 1.20.2; pip-audit 2.10.1.

### 5c. Parity differences (unresolved, stated)

| Dimension | CI (GitHub) | Local replica | Effect |
|---|---|---|---|
| PostgreSQL major version | 17.12 | 16.15 | Not the same major version. PG 17 behavior not tested locally |
| PostgreSQL build | Alpine / musl | Ubuntu / glibc | Minor |
| Host OS | `ubuntu-26.04` runner | sandbox Linux | Minor |
| Role `bantay` privileges | Official `postgres` image creates `POSTGRES_USER` as a **superuser** (per the image documentation; **not verified in a live container here**) | `bantay` is **not** superuser (`rolsuper = f`) | **Material.** In CI the application and migration role may be a superuser. See the privilege document |
| Network / registry | Docker Hub | Docker Hub unreachable | Blocks running CI's exact image locally |

## 6. PostgreSQL 17 execution status (precise blocker)

- **Pristine `dc7efa3` on PostgreSQL 17:** validated by the existing CI run `49458565385` (section 5a). Verified via GitHub API, not reproduced locally.
- **Candidate on PostgreSQL 17:** **not validated.** The candidate is not on any branch, so no CI run exists for it. Options that would produce it, none authorized in this audit: (a) push the candidate to a new scratch branch and open a pull request, which triggers CI (changes repository state); (b) add a `workflow_dispatch` trigger to the workflow (modifies a workflow, explicitly out of scope); (c) obtain a PostgreSQL 17 server from an approved source for a local run.
- **Local PostgreSQL 17:** not possible in this sandbox. Docker daemon was started but cannot pull `postgres:17-alpine` (Docker Hub DNS fails). `apt` has no `postgresql-17` package. Per instructions, arbitrary release-asset searches were not pursued further.
- Therefore: all local results above are **PostgreSQL 16.15**. PostgreSQL 17 results are limited to the CI run for the pristine tree.

## 7. Candidate fix verification (PostgreSQL 16.15, unchanged source)

Fresh databases, each migrated with `alembic upgrade head` and seeded. Scratch file `candidate_tests/test_zz_candidate_validation.py` (not in the repository).

| Run | Database | Result | Exit |
|---|---|---|---|
| Pristine + scratch | `bantay_unpatched_rerun` | 3 passed, **4 failed** (`test_api_allowed…`, `test_api_denied…`, `test_repeated_api_calls…`, `test_chain_verifies…`). All four fail with HTTP 503 `Authorization audit is unavailable` from `AuditPersistenceError` | 1 |
| Candidate + scratch | `bantay_candidate_rerun` | **7 passed** | 0 |
| Candidate + scratch, full suite | `bantay_full_candidate` | **45 passed, 0 skipped, 0 failed** | 0 |

**Correction to a previous run:** the first rerun of the unpatched tree reported 5 failures. The fifth failure was a defect in my scratch foreign-key test: it copied an existing event as a template, and a fresh database has no events. The test was rewritten to be self-contained, and the two trees were rerun on fresh databases. The candidate source was not changed. The "45 passed" figure from the previous report came from an earlier version of that test and is superseded by the run above.

## 8. Corrections to the previous completion report

1. "37 passed / 8 skipped" on the candidate: correct, but the 8 skips are the 7 scratch PostgreSQL tests and 1 original PostgreSQL test. Now itemized in section 3.
2. "SQLite results are not equivalent to PostgreSQL": stated but not shown. Now shown: the SQLite suite passes on both trees.
3. "Migration round trip passed": it passed, but exit codes were captured through a pipe. Repeated in section 4 with direct exit codes.
4. "PostgreSQL 17 not tested": partly wrong. PostgreSQL 17 **CI** evidence exists for `dc7efa3`; the candidate on PostgreSQL 17 remains untested.
5. "`bantay` is the application role in CI": true, and it is also (per the official image) probably a superuser. The earlier report did not say this.
6. Earlier signer and completeness results did not exist; they are now in the companion documents.

## 9. Status of this reconciliation

- **Implemented:** nothing in the repository. Candidate fix not committed (owner decision 1 remains).
- **Tested:** the commands and results in sections 3–7, on PostgreSQL 16.15 (local) and PostgreSQL 17.12 (GitHub CI, pristine tree only).
- **Proposed:** nothing here.
- **Independently reviewed:** no.
- **Human-approved:** no.
- **Merged:** no.
