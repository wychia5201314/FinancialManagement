# FinancialManagement

A self-hosted, web-based personal finance app (income and expense tracking, budgeting, reconciliation, investments and reports) for Malaysia (MYR). It replaces Quicken for Windows and works the same on Windows and macOS because it runs in the browser.

- Plan and roadmap: [docs/PLAN.md](docs/PLAN.md)
- Status: **Phase 5 (investments and foreign currencies) complete**. Core ledger, Quicken migration (now including investment history), imports, budgets, reports and LHDN reliefs, plus securities, prices, holdings at average cost or FIFO, dividends and gains, foreign-currency accounts with exchange rates, and market values throughout. Reconciliation and period locks arrive in Phase 6.

## Moving your Quicken data across

1. In Quicken for Windows: *File › Export › QIF File*, choose **&lt;All Accounts&gt;** and the full date range, and tick Transactions, Account list, Category list and Classes.
2. In the app: **Import › Quicken (QIF)**, choose the file, and review the accounts, categories and year-end balances. Nothing is written until you press **Import**.
3. On the check screen, type in Quicken's *Account Balances* report figures for each 31 December. Each should show ✓. If not, **Undo this import**, adjust the mapping and import again.

Your Quicken file stays on your own computer or server: run the app locally (below) for the migration. A made-up sample to practise with is in `backend/tests/fixtures/sample_quicken_10y.qif`.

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
