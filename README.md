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

## Try it on your Windows PC or Mac

This runs the whole app on your own computer, exactly as the server will. It's also the private way to do your first Quicken migration. To run it on a cloud server instead, follow [docs/GO-LIVE.md](docs/GO-LIVE.md).

### What to install

| | Windows 10/11 (64-bit) | macOS (Apple silicon or Intel) |
|---|---|---|
| **Docker Desktop** (required) | From docker.com. Allow it to turn on **WSL 2** when it asks, then restart. | From docker.com; pick the Apple-chip or Intel download. |
| **Git** | **Git for Windows** from git-scm.com. It includes **Git Bash**, which you'll use to type the commands below. | Run `xcode-select --install` in Terminal, or install **GitHub Desktop**. |
| **Browser** | Chrome or Edge | Safari or Chrome |
| **Authenticator app** | Google or Microsoft Authenticator on your phone. Two-factor sign-in is required. | Same |

Docker Desktop is free for personal use. You don't need to install Python, Node.js, PostgreSQL or Tesseract: they all run inside Docker.

**PC requirements:**
- Memory: 8 GB or more.
- Disk: about 5 GB free.
- Windows only: virtualisation must be on in the BIOS. Docker Desktop will tell you if it isn't.

### Running it (about 15 minutes the first time)

1. **Start Docker Desktop** and wait until it says it's running.
2. Open **Git Bash** (Windows) or **Terminal** (Mac).
3. **Download the app.** The repository is private, so Git will ask you to sign in to GitHub; a browser window opens for that. Alternatively, download the ZIP from the repository page on GitHub while signed in.

```bash
git clone https://github.com/wychia5201314/FinancialManagement.git && cd FinancialManagement
```

4. **Create the settings file:**

```bash
cp .env.example .env
```

5. **Make a secret key** (this works the same on Windows and Mac):

```bash
docker run --rm python:3.12-slim python -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

6. **Edit the settings.** Open `.env` in Notepad (Windows) or TextEdit (Mac) and set these three lines:
   - `POSTGRES_PASSWORD=` any long password you make up
   - `ENCRYPTION_KEY=` the key printed in step 5
   - `COOKIE_SECURE=false`, because a local trial uses plain http

   **Save both the password and the key in your password manager.** Your data and sign-in depend on them.

7. **Build and start.** The first time takes 5 to 10 minutes:

```bash
docker compose up -d --build
```

8. **Create your account.** You'll be asked for a password of at least 12 characters:

```bash
docker compose exec api python -m app.cli create-user owner
```

9. **Open http://localhost:8080** in your browser and sign in. Scan the QR code with your authenticator app and **save the recovery codes**.

### Good to know

- **Stopping and starting:** stop with `docker compose down` and start again with `docker compose up -d`. Your data is kept. **Never add `-v`** to the stop command, because that deletes all the data.
- **Updating:** run `git pull` in the app folder, then the step 7 command again.
- **What works locally:** everything. That includes the Quicken import, receipt reading, PDF statements, SimplyGo screenshots, daily share prices, the forecast and alerts.
- **Notifications:** you can turn on notifications on the PC in Chrome or Edge. Phone notifications and installing the phone app need the server set up as described in [docs/GO-LIVE.md](docs/GO-LIVE.md), because phones can't reach `localhost` on your PC.
- **Forgotten password or lost phone:** see "Backups and recovery" below.

### Backups and recovery

Nightly backups go to `BACKUP_DIR` (default `./backups`), kept for 30 days. With `OFFSITE_REMOTE` and `AGE_RECIPIENT` set, each one is also encrypted with your age public key and copied to cloud storage (see [deploy/offsite/README.md](deploy/offsite/README.md)). **Settings › System** shows when the last backup ran.

To check that the newest backup restores, without touching your data:

```bash
scripts/restore-drill.sh
```

To restore one, which replaces all current data (it backs up the current data first):

```bash
scripts/restore.sh backups/finance-YYYYMMDD-HHMMSS.dump
```

**Keep `.env` safe.** In particular, keep `ENCRYPTION_KEY` with your backups. If you lose your phone and your recovery codes, reset two-factor (in the app folder, or on the server):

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
