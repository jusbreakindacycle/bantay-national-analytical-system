# Local synthetic development

This is a **synthetic-only engineering demonstrator**, not an operational BANTAY deployment. It has no real source connectors, government credentials, operational personal data, or live investigative capability.

## Prerequisites
- Docker Engine and Docker Compose v2 for the complete local stack
- Node.js 26.x and npm
- Python 3.13.x
- Git

The web app uses pinned Next.js, React and Playwright dependencies. The committed npm lockfile and `npm ci` are used for repeatable dependency installation. The backend uses Python 3.13, FastAPI, SQLAlchemy, Alembic and PostgreSQL.

## Start the complete stack
From the repository root, copy `.env.example` to `.env`, then run:

```bash
cp .env.example .env
docker compose up --build
```

Open `http://127.0.0.1:3000`. API health is at `http://127.0.0.1:8000/healthz`. PostgreSQL is not published to the host. The Docker network is internal-only. The API applies Alembic migrations and seeds deterministic fixtures before serving requests. The seed refuses to run unless `BANTAY_ENV=synthetic`.

Stop with `docker compose down`. Remove the local synthetic database only for a clean reset with `docker compose down --volumes`.

## Run services without Docker

From `backend/`:

```bash
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
export BANTAY_ENV=synthetic
export DATABASE_URL='sqlite+pysqlite:///./bantay.synthetic.db'
alembic upgrade head
python -m bantay.synthetic.seed
uvicorn bantay.api.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal, from `apps/analyst-web/`:

```bash
npm ci
npm run dev
```

The UI calls only the local health endpoint. The API's `X-Synthetic-Actor` header is a fixture adapter for synthetic testing only. It is not production authentication and must never be enabled with operational data. The API and seeding command default to a disabled environment unless synthetic mode is explicitly selected.

## Verify

Backend, from `backend/`:

```bash
ruff format --check src tests migrations
ruff check src tests migrations
mypy src/bantay --strict
pytest --cov=bantay --cov-report=term-missing
pip-audit
```

Frontend, from `apps/analyst-web/`:

```bash
npm ci
npm audit --audit-level=high
npm run format:check
npm run lint
npm run typecheck
npx playwright install chromium
npm run test:e2e
npm run build
```

All fixtures are fabricated. The sample legal-basis string is synthetic and is not legal authorization. This demo proves a narrow software boundary only; it does not establish legal authority, identity assurance, independent audit custody, production readiness, or access to external sources.
