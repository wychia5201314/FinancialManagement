# Personal Financial Management App: Development Plan

**Goal:** Replace Quicken with a self-owned, web-based app (browser front end and a real database) that works the same way on **Windows and macOS**. It tracks daily income and expenses, budgets and net worth, and keeps the accounting discipline that makes the numbers trustworthy.

---

## 1. Guiding principles (the accountant's view)

1. **Double-entry under the hood, simple on the surface.** Every transaction is stored as balanced postings (debits = credits), and the user still just "spends RM/$ 45.20 at Grocery from Checking". This is how Quicken, GnuCash and every serious ledger stay consistent. It makes transfers, credit cards, loans, refunds and split transactions correct by construction.
2. **Money is never a floating-point number.** Amounts are stored as `NUMERIC(19,4)` (or integer minor units) and rounded explicitly.
3. **Nothing is silently deleted.** Edits are audited. Reconciled transactions are locked. Closed periods can't be changed without unlocking them on purpose.
4. **Reconciliation is a first-class feature.** A ledger that is never matched to the bank statement is only an estimate.
5. **You own the data.** It is a standard SQL database with one-click export (CSV/QIF/OFX/JSON) and automatic backups. There is no vendor lock-in, unlike Quicken.
6. **Cross-platform comes from the browser.** All business logic lives on the server. Windows and macOS are just browsers, so behaviour is identical on both.

---

## 2. Recommended architecture

```
 ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
 │ Windows PC   │   │  MacBook     │   │ Phone (PWA)  │
 │ (any browser)│   │ (any browser)│   │  optional    │
 └──────┬───────┘   └──────┬───────┘   └──────┬───────┘
        └────────── HTTPS (private network / VPN) ───┘
                          │
              ┌───────────▼────────────┐
              │  Web App container     │
              │  • React + TypeScript UI│
              │  • FastAPI (Python) API │
              └───────────┬────────────┘
                          │
              ┌───────────▼────────────┐
              │  PostgreSQL database   │──► nightly encrypted backup
              └────────────────────────┘     (off-site + local)
```

### Technology stack

| Layer | Choice | Why |
|---|---|---|
| Front end | **React + TypeScript + Vite**, component library (Mantine or MUI), TanStack Table for registers, Recharts/ECharts for charts | Fast, spreadsheet-like registers that look and behave the same in Chrome, Edge and Safari on Windows and Mac |
| Back end API | **Python 3.12 + FastAPI**, SQLAlchemy 2, Alembic migrations, Pydantic | Python's `Decimal` handles money well, and Python has mature libraries for financial file parsing (OFX/QFX, QIF, CSV) and reporting (pandas) |
| Database | **PostgreSQL 16** | ACID transactions, `NUMERIC` type, check constraints and triggers to enforce balanced entries, strong backup tooling |
| Packaging | **Docker Compose** (app + db + backup job) | One command to run on Windows (Docker Desktop/WSL2), macOS (Docker Desktop/OrbStack), a NAS or a cloud VPS |
| Auth | Username/password (Argon2 hash) + **TOTP 2FA**, HTTP-only session cookies | This is financial data, so 2FA is mandatory |
| Remote access | **Tailscale** (private VPN) or Cloudflare Tunnel | Use the app from anywhere without exposing a port to the internet |

**Alternative (if you prefer one language):** use Node/TypeScript end to end (NestJS + Prisma). It is equally viable. Python is recommended for the import and reporting strengths.

### Where to host it (pick one)

| Option | Cost | Pros | Cons |
|---|---|---|---|
| **A. Always-on home box** (mini PC / NAS / old laptop) | ~free | Data never leaves home | You maintain the hardware |
| **B. Small cloud VPS** (DigitalOcean, Hetzner, Lightsail) | ~US$5–10/mo | Always available, easy off-site | Data lives with a provider (encrypt the backups) |
| **C. Run locally on one laptop** | free | Simplest start | Only reachable when that laptop is on; the other machine needs the network |

**Recommendation:** start with **C** during development, then move to **A or B** with Tailscale, so the Windows PC and the Mac both reach the *same* database at all times. Never keep two copies of the database and try to sync them.

---

## 3. Functional scope

### 3.1 Core ledger (Quicken parity)
- **Accounts:** checking, savings, cash, credit card, loan/mortgage, investment, asset (property, vehicle), other liability. Each has a currency, an opening balance and a status (open/closed/hidden).
- **Register view** per account: date, payee, category, memo, amount, cleared status (`uncleared`, `cleared`, `reconciled`) and running balance. Keyboard-first entry, as in Quicken.
- **Split transactions** (one receipt across many categories).
- **Transfers** between accounts, such as a credit card payment or savings top-up, which never count as income or expense.
- **Category hierarchy** (Income › Salary, Expense › Auto › Fuel …) with tax-relevant flags.
- **Payees** with default category and memo. **Tags** for cross-cutting labels (e.g. "Trip-Japan-2026").
- **Scheduled and recurring transactions** (rent, salary, subscriptions) with reminders and auto-post.
- **Attachments:** photo or PDF of receipts and statements.

### 3.2 Importing (getting off Quicken)
- **One-time Quicken migration:** export from Quicken as **QIF** (Quicken for Windows) or **CSV** (Quicken for Mac and Windows), then use an import wizard that maps accounts and categories. The data goes into a *staging* area first, and is committed only after you review it and the balances match Quicken's.
- **Ongoing bank and card imports:** OFX/QFX/CSV files downloaded from your banks, with:
  - duplicate detection (date + amount + fuzzy payee + bank FITID)
  - **auto-categorisation rules** ("payee contains GRAB → Transport › Ride-hailing")
  - transfer matching (the same amount out of one account and into another within ±3 days)
- *Later/optional:* direct bank feeds through an aggregator (Plaid, SaltEdge, GoCardless, depending on your country). These cost money and need careful security review.

### 3.3 Budgeting
- **Monthly budget per category**, with an annual view (12 columns, like Quicken's budget grid).
- **Budget vs Actual** with variance (amount and %) and colour thresholds.
- **Rollover** option per category (unspent money carries forward, which suits irregular expenses like car maintenance).
- **Sinking funds / goals** (insurance premium, holiday, emergency fund at 6× monthly expenses).
- Optional views: **zero-based** ("give every dollar a job") and **50/30/20** (needs/wants/savings).

### 3.4 Reconciliation and controls
- Statement reconciliation wizard: enter the statement end date and ending balance, tick off cleared items, and the difference must be 0.00 before you can finish. Finished items are locked as *reconciled*.
- **Period close:** lock months that are already reviewed.
- **Audit log** of every create, update and void (who, when, before and after).
- **Data integrity report:** unbalanced entries (should be none), uncategorised transactions, possible duplicates, accounts not reconciled in more than 60 days.

### 3.5 Reports and dashboard
| Report | Accounting equivalent |
|---|---|
| Net worth over time | Balance sheet |
| Income & expense by category (month/quarter/YTD/custom) | Income statement (P&L) |
| Cash flow (in/out, by account) | Cash flow statement |
| Budget vs actual | Variance analysis |
| Spending by payee / tag / trend | Management reporting |
| Tax summary (tax-flagged categories, e.g. medical, education, donations, insurance reliefs) | Tax schedule support |
| Savings rate, expense ratio, debt-to-income, emergency-fund months | Personal financial KPIs |

Everything can be exported to **CSV/Excel and PDF**.

### 3.6 Later phases
- **Investments:** holdings, buy/sell/dividend/split, cost basis (FIFO/average), unrealised and realised gain, asset allocation. Price updates can be manual or come from a feed.
- **Multi-currency:** base currency plus foreign accounts, a daily FX-rate table, and realised and unrealised FX gain.
- **Loans:** amortisation schedule that splits each payment into principal and interest.
- **Household mode:** multiple users with roles (owner/viewer).
- **Mobile PWA** for quick expense capture on the go (installable from the browser, no app store needed).

---

## 4. Data model (core tables)

```sql
-- Chart of accounts: both "real" accounts and categories live here
CREATE TABLE account (
  id            BIGSERIAL PRIMARY KEY,
  parent_id     BIGINT REFERENCES account(id),
  name          TEXT NOT NULL,
  type          TEXT NOT NULL CHECK (type IN
                 ('ASSET','LIABILITY','EQUITY','INCOME','EXPENSE')),
  subtype       TEXT,          -- CHECKING, SAVINGS, CREDIT_CARD, CASH, LOAN, INVESTMENT, CATEGORY …
  currency      CHAR(3) NOT NULL DEFAULT 'USD',
  is_category   BOOLEAN NOT NULL DEFAULT FALSE,  -- income/expense categories
  tax_related   BOOLEAN NOT NULL DEFAULT FALSE,
  is_closed     BOOLEAN NOT NULL DEFAULT FALSE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE payee (
  id               BIGSERIAL PRIMARY KEY,
  name             TEXT UNIQUE NOT NULL,
  default_account  BIGINT REFERENCES account(id)   -- default category
);

-- Transaction header ("journal entry")
CREATE TABLE txn (
  id            BIGSERIAL PRIMARY KEY,
  txn_date      DATE NOT NULL,
  payee_id      BIGINT REFERENCES payee(id),
  memo          TEXT,
  reference     TEXT,           -- cheque no., bank FITID
  status        TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
  import_batch  BIGINT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Postings / splits: SUM(amount) per txn must = 0
CREATE TABLE posting (
  id            BIGSERIAL PRIMARY KEY,
  txn_id        BIGINT NOT NULL REFERENCES txn(id) ON DELETE CASCADE,
  account_id    BIGINT NOT NULL REFERENCES account(id),
  amount        NUMERIC(19,4) NOT NULL,       -- +debit / -credit
  memo          TEXT,
  cleared       TEXT NOT NULL DEFAULT 'U' CHECK (cleared IN ('U','C','R')),
  reconcile_id  BIGINT
);
-- A deferred constraint trigger enforces SUM(amount)=0 per txn at commit.

CREATE TABLE tag (id BIGSERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE txn_tag (txn_id BIGINT REFERENCES txn(id), tag_id BIGINT REFERENCES tag(id),
                      PRIMARY KEY (txn_id, tag_id));

CREATE TABLE budget (
  id          BIGSERIAL PRIMARY KEY,
  account_id  BIGINT NOT NULL REFERENCES account(id),  -- a category
  period      DATE NOT NULL,                           -- first day of month
  amount      NUMERIC(19,4) NOT NULL,
  rollover    BOOLEAN NOT NULL DEFAULT FALSE,
  UNIQUE (account_id, period)
);

CREATE TABLE schedule (           -- recurring transactions
  id BIGSERIAL PRIMARY KEY, template JSONB NOT NULL, rrule TEXT NOT NULL,
  next_date DATE NOT NULL, auto_post BOOLEAN DEFAULT FALSE
);

CREATE TABLE reconciliation (
  id BIGSERIAL PRIMARY KEY, account_id BIGINT REFERENCES account(id),
  statement_date DATE, statement_balance NUMERIC(19,4), completed_at TIMESTAMPTZ
);

CREATE TABLE import_rule (        -- auto-categorisation
  id BIGSERIAL PRIMARY KEY, priority INT, match_field TEXT, match_op TEXT,
  match_value TEXT, set_payee BIGINT, set_account BIGINT, set_tags BIGINT[]
);

CREATE TABLE attachment (id BIGSERIAL PRIMARY KEY, txn_id BIGINT REFERENCES txn(id),
                         filename TEXT, mime TEXT, storage_path TEXT);

CREATE TABLE audit_log (id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ DEFAULT now(),
                        user_id BIGINT, entity TEXT, entity_id BIGINT,
                        action TEXT, before JSONB, after JSONB);

CREATE TABLE period_lock (locked_through DATE NOT NULL);
-- Later: security, price, lot (investments); fx_rate (multi-currency); app_user.
```

**How a simple expense is stored:** "Lunch 25.00 paid by Visa" becomes
`Expense:Food:Dining +25.00` and `Liability:Visa −25.00`, with a net of 0.
The UI only shows *one line* in the Visa register: **Lunch, Dining, −25.00**.

---

## 5. Security and backup

- 2FA login, sessions that time out, rate-limited login attempts.
- HTTPS only. Reached through Tailscale/VPN, with no public port.
- Database and attachment volume on an encrypted disk.
- **3-2-1 backups:** a nightly `pg_dump` (keep 30 daily and 12 monthly copies), one local copy and one encrypted off-site copy (cloud storage). **Test a restore every quarter.**
- Secrets live in `.env` and are never committed. Dependencies are kept updated.

---

## 6. Delivery roadmap

| Phase | Scope | Est. effort* |
|---|---|---|
| **0. Foundation** | Repo, Docker Compose, Postgres, FastAPI and React skeleton, auth + 2FA, CI (lint/tests), migrations | 1–2 weeks |
| **1. Core ledger (MVP)** | Accounts, categories, payees, register with split and transfer entry, balanced-entry enforcement, search/filter | 3–4 weeks |
| **2. Quicken migration + imports** | QIF/CSV/OFX import wizard with staging, duplicate detection, categorisation rules, transfer matching. **Exit criterion: balances agree with Quicken to the cent.** | 2–3 weeks |
| **3. Budgeting + dashboard** | Monthly/annual budget grid, budget vs actual, rollover, dashboard tiles | 2–3 weeks |
| **4. Reports** | Net worth, income & expense, cash flow, tax summary, trends, CSV/PDF export | 2 weeks |
| **5. Controls** | Reconciliation wizard, period lock, audit log, integrity report, scheduled transactions | 2 weeks |
| **6. Hardening & go-live** | Backups and restore test, deploy to home server/VPS, Tailscale, 1-month **parallel run with Quicken** | 1–2 weeks + 1 month parallel |
| **7. Enhancements** | Investments, multi-currency, loans, receipts OCR, PWA, bank feeds | ongoing |

\*Part-time solo developer estimates (with AI assistance). The MVP for daily use (phases 0–3) is about 2–3 months.

### Go-live checklist (from Quicken)
1. Freeze Quicken at a month-end and reconcile every account in Quicken first.
2. Export and import all history. Compare **every account balance** and **YTD income/expense by category**. Both must match exactly.
3. Run both systems in parallel for one month, then close Quicken after one more month-end reconciliation.
4. Keep the final Quicken data file and exports archived (read-only) for record retention (typically 7 years for tax purposes).

---

## 7. Testing strategy
- **Unit tests** for money maths, the split balancer, the budget rollover maths and the import parsers (with real anonymised QIF/OFX samples).
- **Property tests:** for any random set of transactions, the trial balance always equals 0, and net worth equals assets minus liabilities.
- **End-to-end tests** (Playwright) in Chromium, WebKit (Safari engine) and Firefox to prove the app behaves the same on macOS and Windows browsers.

---

## 8. Proposed repository layout
```
FinancialManagement/
├── docker-compose.yml
├── .env.example
├── backend/            # FastAPI app
│   ├── app/{api,models,services,importers,reports}/
│   ├── migrations/     # Alembic
│   └── tests/
├── frontend/           # React + Vite + TS
│   └── src/{pages,components,api,hooks}/
├── scripts/            # backup/restore, seed data
└── docs/               # this plan, ADRs, user guide
```

---

## 9. Open decisions (need your input)
1. **Country and base currency.** These drive tax categories, bank file formats and the choice of bank-feed provider.
2. **Users.** Just you, or the household (spouse/family) with separate logins?
3. **Hosting.** Home server or cloud VPS (see §2)?
4. **Quicken edition.** Windows or Mac, and how many years of history to migrate?
5. **Investments.** Do you track brokerage/retirement holdings in Quicken today, and at what depth (balances only or full lots)?
6. **Who builds it.** Do you want to code it yourself with Claude's help, or have Claude generate most of it phase by phase for your review?
