# Local synthetic development

This is a synthetic-only engineering demonstrator, not an operational BANTAY deployment. It has no real source connectors, government credentials, operational personal data, or live investigative capability.

## Prerequisites
- Docker Engine and Docker Compose v2 for the complete stack
- Node.js 26.x and npm
- Python 3.13.x
- Git

The web app uses Next.js 16.5.1, React 19.3.1, Playwright 1.66.0, and Prettier 3.10.3. The backend uses Python 3.13, FastAPI, SQLAlchemy, Alembic, and PostgreSQL. Exact direct npm versions are declared in package.json. A registry-generated package-lock.json is not included because registry access was unavailable during this implementation. CI installs and audits the declared dependency tree. A committed lockfile remains required for fully reproducible frontend installs.

## Start the complete stack
From the repository root, copy .env.example to .env, then run docker compose up --build.

Open http://127.0.0.1:3000. API health is at http://127.0.0.1:8000/healthz. PostgreSQL is not published to the host. The Docker network is internal-only. The API applies migrations and seeds deterministic fixtures before serving requests. The seed refuses to run unless BANTAY_ENV=synthetic.

Stop with docker compose down. Remove the local synthetic database only for a clean reset with docker compose down --volumes.

## Run without Docker
From backend/, create a Python 3.13 virtual environment, install with python -m pip install -e '.[dev]', set BANTAY_ENV=synthetic and DATABASE_URL=sqlite+pysqlite:///./bantay.synthetic.db, then run alembic upgrade head, python -m bantay.synthetic.seed, and uvicorn bantay.api.main:app --reload --host 127.0.0.1 --port 8000.

In a second terminal, change to apps/analyst-web/, run npm install, then npm run dev.

The UI calls only the local health endpoint. X-Synthetic-Actor is a test-fixture adapter, not production authentication. It must never be enabled for operational data.

## Verify
Backend commands: ruff format --check src tests migrations; ruff check src tests migrations; mypy src/bantay --strict; pytest --cov=bantay --cov-report=term-missing; pip-audit.

Frontend commands: npm audit --audit-level=high; npm run format:check; npm run lint; npm run typecheck; npx playwright install chromium; npm run test:e2e; npm run build.

All fixtures are fabricated. The sample legal-basis string is synthetic and is not legal authorization. This demo proves a narrow software boundary only; it does not establish legal authority, identity assurance, independent audit custody, production readiness, or source access.
