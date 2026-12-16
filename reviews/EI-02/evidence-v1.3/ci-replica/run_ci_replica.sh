#!/usr/bin/env bash
# CI-replica runner: mirrors .github/workflows/ci.yml backend job steps, in order.
# Usage: run_ci_replica.sh <backend_dir> <log_dir> <python3.13>
set -o pipefail
BACKEND="$1"; LOG="$2"; PY="$3"
mkdir -p "$LOG"; SUMMARY="$LOG/steps.txt"; : > "$SUMMARY"
export BANTAY_ENV=synthetic
export DATABASE_URL="postgresql+psycopg://bantay:<REDACTED>@127.0.0.1:5432/bantay"
export PIP_DISABLE_PIP_VERSION_CHECK=1
step() { # name, command...
  local name="$1"; shift
  echo "### $name" | tee -a "$SUMMARY"
  ( "$@" ) 2>&1 | tee "$LOG/$(echo "$name" | tr ' /' '__').log"
  local rc=${PIPESTATUS[0]}
  echo "EXIT $rc :: $name" | tee -a "$SUMMARY"
  return 0
}
cd "$BACKEND" || exit 2
step "pip install -e .[dev]"             bash -c "\"$PY\" -m venv \"$LOG/venv\" && \"$LOG/venv/bin/python\" -m pip install -e '.[dev]'"
export PATH="$LOG/venv/bin:$PATH"
step "alembic upgrade head"              alembic upgrade head
step "seed synthetic fixtures"           python -m bantay.synthetic.seed
step "confirm fixtures"                  python - <<'PY'
from sqlalchemy import text
from bantay.config import Settings
from bantay.database import build_engine
engine = build_engine(Settings.from_environment().database_url)
with engine.connect() as connection:
    assert connection.execute(text("SELECT count(*) FROM synthetic_actors WHERE is_synthetic = true")).scalar_one() == 4
    assert connection.execute(text("SELECT count(*) FROM synthetic_records WHERE is_synthetic = true")).scalar_one() == 2
engine.dispose()
print("fixture assertions passed")
PY
step "ruff format --check"               ruff format --check src tests migrations
step "ruff check"                        ruff check src tests migrations
step "mypy strict"                       mypy src/bantay --strict
step "pytest cov"                        pytest --cov=bantay --cov-report=term-missing
step "pip-audit"                         pip-audit
