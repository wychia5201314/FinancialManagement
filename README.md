# FinancialManagement

A self-hosted, web-based personal finance app (income and expense tracking, budgeting, reconciliation, investments and reports) for Malaysia (MYR). It replaces Quicken for Windows and works the same on Windows and macOS because it runs in the browser.

- Plan and roadmap: [docs/PLAN.md](docs/PLAN.md)
- Status: **Phase 8 (enhancements) built**. The app is complete through investments, foreign currencies, reconciliation and controls, loans, receipts, PDF statements and a phone app, and is packaged for a cloud server with private Tailscale access and encrypted off-site backups.
- **Automatic prices:** shares and ETFs with a quote symbol (e.g. `1155.KL`, `AAPL`) get daily prices, and foreign currencies daily rates, twice a day. The portfolio and dashboard show each day's change.
- **Loans:** amortisation schedules for home loans (daily or monthly rest), hire purchase (Rule of 78) and personal loans; each instalment split into principal and interest; payoff date and what-if.
- **Receipts:** photos or PDFs on transactions, read on your own server (Tesseract) to suggest the shop, date and total, and matched to the transaction with the same amount.
- **Statements:** CSV or PDF (password-protected PDFs too) into the same review, checked against the statement's balances.
- **Phone:** install the app from the browser (Share › Add to Home Screen on iPhone; Install app on Android). **Capture** takes a receipt photo or a quick entry, even without signal.
- **Tax season:** the tax relief report shows which claims have a receipt, and downloads all of a year's receipts as a ZIP (one folder per relief).
- **Retirement & goals:** a year-by-year forecast of EPF, investments and cash to retirement and beyond, against KWSP's benchmarks, with what-ifs; savings goals on track or behind.
- **Insights:** subscriptions and bills found in your history (price rises, ones that stopped), and how this month's spending differs from usual.
- **Alerts:** bills due, budgets running out, large or unusual payments, low balances and backup problems, in the bell, on your phone (installed app) and optionally by email.
- **Commute:** screenshots of the SimplyGo app's history are read on your server into bus and MRT trips and top-ups, recorded in your SimplyGo card's SGD account, with a monthly commute report.
- **Going live: follow [docs/GO-LIVE.md](docs/GO-LIVE.md)** (server, Tailscale, backups, restore drill, Quicken migration and the one-month parallel run).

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
3. For a local trial on your own computer, also set `COOKIE_SECURE=false` (the other defaults already serve the app on http://localhost:8080). On the server, follow [docs/GO-LIVE.md](docs/GO-LIVE.md) instead.
4. Start the stack:

```bash
docker compose up -d --build
```

5. Create your account. You'll be asked for a password of at least 12 characters:

```bash
docker compose exec api python -m app.cli create-user <your-username>
```

6. Open http://localhost:8080 (or `https://<your domain>` on the server) and sign in. On first sign-in, scan the QR code with an authenticator app and **save the recovery codes**.

Nightly backups go to `BACKUP_DIR` (default `./backups`), kept for 30 days. With `OFFSITE_REMOTE` and `AGE_RECIPIENT` set, each one is also encrypted with your age public key and copied to cloud storage (see [deploy/offsite/README.md](deploy/offsite/README.md)). **Settings › System** shows when the last backup ran.

To check that the newest backup restores, without touching your data:

```bash
scripts/restore-drill.sh
```

To restore one, which replaces all current data (it backs up the current data first):

```bash
scripts/restore.sh backups/finance-YYYYMMDD-HHMMSS.dump
```

**Keep `.env` safe.** In particular, keep `ENCRYPTION_KEY` with your backups. If you lose your phone and your recovery codes, reset two-factor from the server:

```bash
docker compose exec api python -m app.cli reset-2fa <your-username>
```

A forgotten password is reset the same way, with `reset-password <your-username>`. To update the server to a new version, run `deploy/update.sh`: it takes a backup, pulls, rebuilds and checks the app is up.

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
