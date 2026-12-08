# FinancialManagement

A self-hosted, web-based personal finance app (income and expense tracking, budgeting, reconciliation, investments and reports) for Malaysia (MYR). It replaces Quicken for Windows and works the same on Windows and macOS because it runs in the browser.

- Plan and roadmap: [docs/PLAN.md](docs/PLAN.md)
- Status: **Phase 1 (core ledger) complete**. Accounts, categories, payees, and an account register with split and transfer entry. Quicken import arrives in Phase 2.

## Stack

| Part | Technology |
|---|---|
| UI | React + TypeScript + Mantine (`frontend/`) |
| API | Python 3.12, FastAPI, SQLAlchemy, Alembic (`backend/`) |
| Database | PostgreSQL 16 |
| Web server | Caddy (serves the UI, automatic HTTPS, proxies `/api`) |
| Packaging | Docker Compose |

## Run the whole app (the way the server will)

Needs Docker Desktop (Windows/macOS) or Docker Engine (Linux).

1. Copy `.env.example` to `.env`.
2. Fill in `POSTGRES_PASSWORD` (any long random string) and `ENCRYPTION_KEY` (output of `scripts/generate-key.sh`).
3. For a local trial, also set `SITE_ADDRESS=:80`, `COOKIE_SECURE=false` and `HTTP_PORT=8080`.
4. Start the stack:

```bash
docker compose up -d --build
```

5. Create your account. You'll be asked for a password of at least 12 characters:

```bash
docker compose exec api python -m app.cli create-user <your-username>
```

6. Open http://localhost:8080 (or `https://<your domain>` on the server) and sign in. On first sign-in, scan the QR code with an authenticator app and **save the recovery codes**.

Nightly backups go to `BACKUP_DIR` (default `./backups`). To restore one, which replaces all current data:

```bash
scripts/restore.sh backups/finance-YYYYMMDD-HHMMSS.dump
```

**Keep `.env` safe.** In particular, keep `ENCRYPTION_KEY` with your backups. If you lose your phone and your recovery codes, reset two-factor from the server:

```bash
docker compose exec api python -m app.cli reset-2fa <your-username>
```

## Development

Start a database only:

```bash
docker compose -f docker-compose.dev.yml up -d
```

Backend (from `backend/`):

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

```bash
export DATABASE_URL=postgresql+psycopg://finance:finance@localhost:5432/finance ENCRYPTION_KEY=$(../scripts/generate-key.sh) COOKIE_SECURE=false
```

```bash
alembic upgrade head && uvicorn app.main:app --reload
```

Tests need a `finance_test` database. Set `TEST_DATABASE_URL` to point to it:

```bash
ruff check . && pytest
```

Frontend (from `frontend/`). This serves http://localhost:5173 and proxies `/api` to port 8000:

```bash
npm install && npm run dev
```

```bash
npm run typecheck && npm test
```

API docs are at `/api/docs` while the API is running.
