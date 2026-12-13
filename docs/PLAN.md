# Personal Financial Management App: Development Plan

**Goal:** Replace Quicken with a self-owned, web-based app (browser front end and a real database) that works the same way on **Windows and macOS**. It tracks daily income and expenses, budgets and net worth, and keeps the accounting discipline that makes the numbers trustworthy.

## Decisions (8 Dec 2026)

| Question | Decision | What it changes |
|---|---|---|
| Country / base currency | **Malaysia, MYR** | Amounts shown as `RM 1,234.50`; time zone Asia/Kuala_Lumpur; LHDN tax-relief reporting; Malaysian bank CSV formats; EPF/ASB/PRS/SSPN account types |
| Users | **Single user (owner only)** | No household roles; one account created from the server console |
| Hosting | **Cloud server** | Docker Compose on a small VPS, HTTPS by Caddy, reached privately through Tailscale (see §2) |
| Quicken | **Quicken for Windows, 10 years of history** | QIF export is the migration path; balances checked at every year-end, not only today |
| Investments | **Yes, tracked in Quicken** | Investments move from "later" into the core roadmap (Phase 5), since their history must be migrated before Quicken is retired |
| Who builds | **Claude builds phase by phase; owner reviews** | Each phase lands as reviewable commits on `feat/new-development` with tests and a short demo checklist |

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

**Decision: B, a cloud VPS.** Choose a Singapore or Malaysia region for low latency from Malaysia, with 2 vCPU and 2–4 GB RAM (about US$12–24 a month on DigitalOcean, Linode, Vultr, Lightsail, or AWS `ap-southeast-5`). Both the Windows PC and the Mac use the *same* database through the browser. Never keep two copies of the database and try to sync them. The server is reached through **Tailscale**, so the app is not exposed to the public internet.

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

### 3.7 Malaysia-specific requirements
- **Currency and formatting:** MYR with 2 decimals; foreign-currency accounts (e.g. USD brokerage, SGD savings) with a daily FX-rate table and reports converted to MYR.
- **LHDN income tax reliefs:** expense categories can be tagged with a *relief group* (e.g. lifestyle, medical, parents' medical, education fees, EPF + life insurance, PRS, SSPN, SOCSO, childcare, EV charging). Each **year of assessment** has its own relief cap table, because the caps change with each Budget. Nothing is hard-coded. The tax report shows claimed vs cap per relief for a YA, plus a list of receipts, to support e-Filing (keep receipts for 7 years).
- **Retirement and savings vehicles:** EPF/KWSP (Akaun Persaraan, Akaun Sejahtera, Akaun Fleksibel), ASB/ASNB units, Tabung Haji, PRS and SSPN as asset account subtypes. Each can hold a balance with dividend postings, and can be tracked as an investment where that makes sense.
- **Investments:** Bursa Malaysia shares (board lots of 100 units), unit trusts, and foreign stocks/ETFs held in USD; dividends (single-tier, tax-exempt in Malaysia); bonus issues, rights issues and share splits.
- **Bank imports:** Malaysian banks (Maybank2u, CIMB Clicks, Public Bank, RHB, Hong Leong, etc.) mostly offer CSV or PDF statements, and OFX rarely. The importer ships **per-bank CSV mapping templates**, and PDF statement parsing is a later enhancement. No consumer bank-feed aggregator has good Malaysian coverage today, so bank feeds are out of scope.
- **Data protection (PDPA):** host in-region (AWS Malaysia `ap-southeast-5`, or a Singapore-region VPS), use an encrypted disk and encrypted off-site backups.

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

| Phase | Scope | Status / effort* |
|---|---|---|
| **0. Foundation** | Repo, Docker Compose (Postgres, API, Caddy, nightly backup), FastAPI + React skeleton, password + mandatory TOTP 2FA with recovery codes, session security, audit log, CI | ✅ **Done** (8 Dec 2026) |
| **1. Core ledger (MVP)** | Chart of accounts (incl. EPF/ASB/credit card subtypes), categories, payees, tags, register with split and transfer entry, balanced-entry enforcement in the database, search/filter, MYR formatting | ✅ **Done** (9 Dec 2026) |
| **2. Quicken migration (banking) + imports** | QIF importer for 10 years of Quicken for Windows banking, card, cash and loan accounts, with staging and review; Malaysian bank CSV templates; duplicate detection; categorisation rules; transfer matching. **Exit criterion: every account balance agrees with Quicken to the sen at each of the 10 year-ends.** | ✅ **Built** (9 Dec 2026). Tested on a synthetic 10-year file; the exit criterion is confirmed when you import your own file |
| **3. Budgeting + dashboard** | Monthly/annual budget grid, budget vs actual, rollover, sinking funds, dashboard tiles | ✅ **Done** (10 Dec 2026) |
| **4. Reports** | Net worth, income & expense, cash flow, **LHDN tax-relief summary by YA**, trends, CSV/PDF export | ✅ **Done** (11 Dec 2026) |
| **5. Investments + multi-currency** | Securities, prices, lots (average cost, as used in Malaysia), dividends, corporate actions, migration of Quicken investment history, USD/SGD accounts and FX rates. **Exit: holdings and cost basis match Quicken.** | ✅ **Built** (11 Dec 2026). Tested on a synthetic history; the exit check is confirmed with your own file |
| **6. Controls** | Reconciliation wizard, period lock, integrity report, scheduled transactions | ✅ **Done** (11 Dec 2026) |
| **7. Go-live on cloud** | VPS provisioning, Tailscale, off-site encrypted backups, tested restore, **1-month parallel run with Quicken** | 🟡 **Prepared** (11 Dec 2026): server setup, backups and the guide are built. Renting the server, importing your data and the parallel run are your steps, in [GO-LIVE.md](GO-LIVE.md) |
| **8. Enhancements** | Loans/amortisation, receipt capture and OCR, PDF statement import, phone PWA | ✅ **Built** (12 Dec 2026). PDF layouts are tested on made-up statements; check your own banks' PDFs on first import |

\*Estimates are for steady part-time review cycles. The app is usable for daily entry after Phase 3. Quicken can be retired after Phase 7.

### Go-live checklist (from Quicken)
1. Freeze Quicken at a month-end and reconcile every account in Quicken first.
2. In Quicken for Windows: *File › Export › QIF File*, choose **All accounts** and tick transactions, account list, category list, memorized payees and security list. Import into staging. Compare **every account balance at each year-end for all 10 years**, the **income/expense totals by category for each year**, and **investment holdings and cost basis**. All must match exactly.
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

## 9. Phase 0: what was built

- **Backend** (`backend/`): FastAPI app, SQLAlchemy models, an Alembic migration (`0001`) for `app_user`, `user_session`, `recovery_code` and `audit_log`, and the CLI (`create-user`, `reset-2fa`).
- **Security:**
  - Argon2 password hashing, with a minimum of 12 characters.
  - Mandatory TOTP two-factor sign-in. The secret is stored encrypted, and a code can't be used twice.
  - 10 one-time recovery codes, stored hashed.
  - Server-side sessions with a 60-minute idle timeout and a 12-hour maximum. The session token is replaced after sign-in.
  - HttpOnly, SameSite=Strict cookies, plus a CSRF header check.
  - Lockout for 15 minutes after 5 failed attempts.
  - Every security event is written to the audit log.
- **Frontend** (`frontend/`): React + TypeScript + Mantine, with sign-in, QR enrolment, recovery codes, the app layout, a placeholder dashboard and Settings (change password, new recovery codes).
- **Deployment:** `docker-compose.yml` runs Postgres, the API, Caddy and a backup job. Caddy serves the UI, provides HTTPS and sets strict security headers. The backup job writes a nightly `pg_dump` at 02:00 MYT and keeps 30 days. `scripts/restore.sh` restores a backup.
- **CI:** GitHub Actions run ruff, pytest against Postgres, TypeScript type checks, vitest and the Docker image builds.
- **Tests:** 16 backend tests and 5 frontend tests. The full stack was also checked end to end in a browser.

## 10. Phase 1: what was built

**Data and rules (backend)**
- **Migration `0002`** adds `account`, `payee`, `tag`, `txn`, `posting` and `txn_tag`. It also seeds three system accounts (Opening Balance Equity, Uncategorised, Uncategorised Income) and 73 default Malaysian categories, such as Transport › Tolls, Taxes › Income Tax (PCB), Taxes › SOCSO & EIS, and Giving › Zakat.
- **Every transaction balances, enforced by the database.** A trigger rejects any transaction whose postings don't sum to exactly 0.00, or that has fewer than two postings, even if the API is bypassed. The API also gives a plain-English error first.
- **Money is exact.** Amounts are stored as `NUMERIC(19,4)`, the API accepts at most 2 decimals, and amounts are always sent as strings. The screens do their sums in whole sen, never in floating point.
- **Sign convention:** debit is positive. Liabilities show as negative (money owed), and net worth is the sum of all asset and liability balances.
- **Account kinds:** current, savings, cash, e-wallet, fixed deposit, EPF, ASB, Tabung Haji, PRS, SSPN, investment, property, vehicle, money owed to me, credit card, home loan, hire purchase, personal loan and PTPTN.
- **Opening balances** are recorded as a transaction against Opening Balance Equity, as Quicken does.
- **Controls:**
  - *Void* keeps a transaction on record but takes it out of every balance.
  - *Delete* removes it, keeping a full copy in the audit log. Every create, edit, void, delete and cleared change is audited.
  - Reconciled transactions are locked; the reconciliation wizard comes in Phase 6.
  - Accounts with history can be closed only at a zero balance, and are never deleted.
  - A category in use can be deleted only by moving its transactions to another category.
- **Payees** are created automatically and learn their default category.
- **Register:** newest first, with a true running balance even when filtered. You can search by payee, memo, reference or amount, and filter by date range.
- **Dashboard summary:** net worth, assets and liabilities at month end; income, spending and savings rate for the month.

**Screens**
- **Dashboard:** real figures, with a month picker.
- **Accounts:** grouped by kind, with totals and net worth. You can add, edit, close and reopen accounts.
- **Account register:** Quicken-style entry form with payee autocomplete, category or transfer, withdrawal or deposit (charge or payment for cards), memo, tags and cleared status. The split editor shows how much is left to assign, and negative lines handle deductions such as EPF and PCB from salary. Click a row to edit, void or delete it. Click the cleared mark to toggle it.
- **Categories** (two-level tree: add, rename, move, delete with reassignment) and **Payees** (rename, default category).
- **Dates** always display and accept DD/MM/YYYY, whatever the browser's language setting.
- **Phones:** the register becomes a compact list, with the entry form behind a "+ New transaction" button.

**Verification**
- 41 backend tests and 10 frontend tests.
- A full browser walkthrough: four accounts, a purchase, a bill, two transfers, a salary split into EPF, PCB and SOCSO, an edit, a void, a delete, cleared toggles, search and a typed date. All balances matched hand calculations to the sen. For example, net worth was RM 103,386.17 and the savings rate 82.7%.

---

## 11. Phase 2: what was built

**Quicken (QIF) migration**
- **Reads Quicken for Windows' "export all accounts" QIF:**
  - Registers: bank, cash, credit card, other-asset and other-liability.
  - Plus the account list, the category list (income or expense) and classes, which become tags here.
  - Fields read: dates, amounts, cleared and reconciled flags, cheque numbers, payees, memos, categories and splits.
  - Quicken's own date forms are understood (`1/31'16`, `1/ 5'16`, `12/31/99`).
  - Day-first or month-first order is detected. When every date could be read either way, the review screen asks you to confirm.
  - Windows (cp1252) and UTF-8 text both work.
- **Investment accounts are not imported yet.**
  - Their transactions are counted and skipped until Phase 5.
  - Money moved into and out of them is kept, so the bank balances still agree with Quicken.
- **Each transfer is imported once.**
  - Quicken writes a transfer in both registers. The importer pairs the two copies: on the same date first, then within 7 days.
  - It keeps one transaction and carries over the other side's cleared or reconciled flag.
  - When one side is part of a split (e.g. a salary split with a line to [EPF]), the split side is kept.
  - Unpaired transfers are imported once and listed for checking.
- **Clean-up:** Quicken's zero-amount voids are skipped. A split whose lines don't add up to its total has the difference put in Uncategorised, with a warning. An opening balance (a transfer to the account itself) goes to Opening Balance Equity.
- **Review before anything is written:**
  - **Accounts** are suggested from Malaysian names: EPF/KWSP, ASB, Tabung Haji, PRS, SSPN, Touch 'n Go/GrabPay/Boost, FD, current, savings, home loan, hire purchase and PTPTN. For each one you choose: create new, import into an existing account, or leave out. Transfers to a left-out account go to Uncategorised.
  - **Categories** are matched to the app's Malaysian list: Auto:Fuel → Transport : Fuel, Tax:PCB → Taxes : Income Tax (PCB), Charity:Zakat → Giving : Zakat, and so on. The rest are created under their Quicken parent.
  - The screen also shows the balance of every account at each year-end, and transactions already in the ledger (same account, date and amount), which are left out by default.
- **Commit and undo:**
  - The commit runs in one database transaction and writes one audit entry for the whole batch, not 10,000.
  - New payees learn their usual category.
  - **Undo** removes the batch's transactions, and the accounts, categories and payees it created if nothing else uses them.
- **Verification screen:** type in Quicken's Account Balances figure for each 31 December. Each figure shows ✓ when it matches, or "off by …" when it doesn't.

**Bank statement (CSV) import**
- **Columns are found automatically:**
  - The header is found even below a bank's preamble lines, and the separator and date order are detected.
  - Amounts can be one column or debit and credit columns.
  - Malaysian amount forms work: `45.20-`, `(45.20)`, `1,000.00 DR`, `RM`.
  - Card statements, where purchases show as positive, are spotted and their signs flipped.
  - A layout can be saved as a profile, e.g. "Maybank2u".
- **Matching:**
  - Each row gets a fingerprint, so importing the same statement again finds every row.
  - A transaction already entered by hand (same amount within 3 days) is flagged.
  - A row that is the other side of a transfer already imported from another account's statement completes that transfer, and undo restores it.
- **Categorisation rules** (contains / starts with / is exactly → payee and/or category), then the payee's usual category, then Uncategorised. Every row's payee, category and include/exclude can be changed before importing.

**Other changes**
- **Reconciled transactions:** the category, payee, memo and tags can be changed; the date and the reconciled amounts stay locked.
- **Payees:** merge different spellings into one, and remove unused payees.
- **New screens:** Import (Quicken, bank statement, history with undo), the review screens, and Rules.

**Verification**
- 74 backend tests and 10 frontend tests.
- `backend/tests/fixtures/make_sample_qif.py` writes a realistic, entirely made-up 10-year Quicken file, `sample_quicken_10y.qif`:
  - 13 accounts and 12,344 register entries, including salary splits into EPF, PCB and SOCSO, card payments, loan instalments split into principal and interest, ATM withdrawals, Touch 'n Go reloads, an investment account, a void and classes.
  - It also writes the balances Quicken would report.
- After import, **all 12 accounts agree to the sen at all 10 year-ends.**
  - 10,476 transactions are imported and 1,865 transfers are paired, with none left unpaired.
  - The commit takes about 5 seconds.
- A browser walkthrough covered:
  - The Quicken import, with a mapping change.
  - Verification, including a deliberately wrong figure being flagged.
  - Rules.
  - A Maybank CSV statement: the column layout was saved, a transfer already recorded from Quicken was spotted, and rules were applied.
  - History, and merging payees.
  - The phone layout.

---

## 12. Phase 3: what was built

**Budget (backend: migration `0004`, `app/services/budget.py`)**
- **One amount per category per month**, always positive: planned spending for an expense category, or planned income for an income category. Clearing an amount removes it.
- **Parents add up their children.** A parent category's row shows the total of its subcategories, both budget and actual.
- **Budget vs actual for any month.** Each category shows budget, amount rolled over, actual, remaining and % used, with a status that is never colour alone:
  - ✓ On track below 90%
  - ● Near limit from 90%
  - ▲ Over
  - – No budget: spending in a category without one
- **Rollover per expense category.** What's left at month-end carries into the next month. Overspending carries too, so an expensive month is made up later. Use it for irregular costs such as car servicing.
- **Year grid.** 12 editable months per category, with the actual under each figure (in red when over), the year's total and last year's actual. Each row has fill tools:
  - the same amount every month
  - a yearly total spread over 12 months to the sen (for insurance, road tax, assessment)
  - last year's actuals, month by month
  - last year's monthly average
  - clear the year
- **Copy last month's budget** into this month. Categories that already have an amount are left alone.
- **Zero-based view.** "Left to budget" is planned income less planned spending.
- **50/30/20 on after-tax income.**
  - Expense categories are grouped as Needs, Wants or Tax. Defaults are seeded (e.g. Food is a need, but Dining Out and Food Delivery are wants), and subcategories inherit their parent's group.
  - Tax (PCB, SOCSO) comes off income first, and savings is what is left. Both planned and actual are shown.
- **Deleting a category** that has transactions moves its budget to the category the transactions move to.

**Goals and sinking funds**
- **A goal has a target and an optional date.** Its progress follows the balances of the asset accounts that hold the money (savings, FD, ASB), or an amount typed in by hand. With a date, the goal shows how much to save each month to reach it.
- **An emergency fund's target is N months of average spending** over the last 6 complete months, leaving out tax. Goals can be archived.

**Dashboard**
- **Existing tiles:** net worth, income, spending and savings rate.
- **New cards:**
  - **Budget this month:** spent against available, plus the categories that are over or near their limit.
  - **Emergency fund cover:** cash, bank, e-wallets and FDs against average monthly spending.
  - **50/30/20:** this month's split.
- **Charts** (validated colour-blind-safe palette, hover tooltips, every value also available as a table):
  - income and spending over 12 months
  - net worth at each month end
  - spending by category, with the budget marked
- **Goals:** a snapshot of up to four goals.

**Verification**
- 85 backend tests (11 new for budgets, rollover, fill tools, 50/30/20, goals and the dashboard) and 12 frontend tests.
- A browser walkthrough on the 10-year sample:
  - a budget filled from 2025 averages, a yearly total spread over 12 months, and the same amount every month
  - a rollover switched on, and a monthly amount edited
  - three goals: an emergency fund, a dated savings target, and one linked to ASB
  - the dashboard, plus phone layouts

---

## 13. Phase 4: what was built

**Reports** (`app/services/reports.py`; every report downloads as CSV that opens correctly in Excel, and prints or saves as PDF through the browser's print dialog, using a print layout without the menus)
- **Income & expense (P&L):** categories as a tree by month, quarter or year, or one total, with total income, total spending and net saved. It can be limited to one tag (e.g. a trip).
- **Net worth (balance sheet):**
  - each account's balance at every month, quarter or year end, grouped into assets and liabilities
  - totals and net worth, with a chart
- **Cash flow:** for each account, the opening balance, income in, spending out, transfers in and out, and the closing balance. Opening + in − out = closing.
- **Budget vs actual** over any range of months:
  - each category's budget, actual and variance
  - variance is shown as favourable (+, ✓) or adverse (▲), with %
- **By payee or by tag:** spending and income from categorised transactions only (transfers between your own accounts are left out), with the transaction count, the monthly trend and the top 10 as a chart.
- **Financial health** for a year, each with a guide value and ✓ / ▲:
  - savings rate
  - spending (excluding tax) to income
  - debt service ratio: principal repaid plus interest, over income
  - debt to assets
  - emergency-fund cover in months
  - net worth at the start and end of the year

**LHDN tax reliefs** (migration `0005`, `app/services/tax.py`)
- **A relief table for each year of assessment:** name, cap (or no limit), and sub-limits within a relief (vaccination, dental and check-up within medical expenses).
  - YA 2025 is seeded from published guides, with a note on every relief to check it against LHDN. Nothing is hard-coded, and every cap can be edited.
  - "Start YA 2026" copies the table, so you only change what that year's Budget changed.
- **What counts towards a relief** (relief codes carry over from year to year):
  - a linked category's spending; a link on a parent covers its subcategories unless one has its own
  - a tag, which overrides the category (e.g. a phone bought under Personal, tagged for Lifestyle)
  - deposits into PRS accounts, and SSPN deposits less withdrawals
  - amounts entered by hand (EPF employee share from the EA form, each child, spouse)
  - refunds reduce a claim
  - defaults link life insurance and takaful, medical insurance, dental, SOCSO/EIS, childcare, course fees, books, electronics, internet and sports
- **The report for a YA:**
  - for each relief: the cap, the amounts from spending, accounts and entered by hand, the claimable amount, and how much is left or over the cap
  - the total relief you can claim
  - a click on any relief shows its receipts: date, payee, category, memo, reference and amount
  - the CSV lists every receipt under its relief, to support e-Filing and the 7-year record keeping

**Verification**
- 96 backend tests (11 new): every report against hand-worked figures, CSV output, and tax reliefs. The tax tests cover caps, sub-limits, tags overriding categories, refunds, PRS and SSPN, amounts entered by hand, per-year tables and linking rules.
- 12 frontend tests.
- A browser walkthrough of every report on the 10-year sample, a CSV download, the tax screen (an EPF amount entered by hand, a new category link, receipts opened), the print layout and the phone layout.

---

## 14. Phase 5: what was built

**Investments** (migration `0006`, `app/services/invest.py`)
- **Securities** can be shares, unit trusts, ETFs, REITs, bonds or sukuk. Each has a currency, an exchange and a lot size (100 for Bursa).
- **Prices** are entered by hand, pasted as "SYMBOL, price, date", or imported from Quicken. Holdings use each security's latest price on or before the day you choose.
- **Investment transactions:**
  - buy, sell, dividend (with withholding tax), dividend reinvested, bonus issue
  - split or consolidation (any ratio), units moved in or out at cost
  - interest, fee
- **Cost of units sold** is set per account: **average cost** (the Malaysian practice, and the default) or **FIFO** (oldest units first, Quicken's default).
  - Every change replays the account's history in date order, so a purchase entered late correctly changes the gain on later sales.
  - Selling more units than are held on that date is refused.
- **What reaches the ledger.** Investment accounts are kept at cost, so the book balance is cash plus the cost of holdings. A purchase needs no ledger entry. The ledger gets only:
  - the realised gain or loss on a sale (to the new **Realised Gains** income category)
  - dividends (less withholding, posted to **Taxes › Withholding Tax**)
  - interest and fees
  - units moved in or out (against Opening Balance Equity)
- **Market value:**
  - investment accounts are shown at market value (latest prices) in net worth, the dashboard, the accounts list, reports, financial-health ratios and goals
  - the book value stays in the ledger
- **Investments page:**
  - **Portfolio:** value as of any date, holdings at cost and at market, unrealised gain, cash, allocation by security and by type, and each account's holdings (units, average cost, cost, price, value, gain).
  - **Transactions:** a form that shows only the fields each action needs, plus edit and delete.
  - **Securities & prices.**
  - **Dividends & gains:** per year, with withholding tax and sale proceeds.
  - **Exchange rates.**

**Foreign currencies**
- **Accounts can be opened in 20 currencies** (USD, SGD, EUR, GBP, AUD, CNY, HKD, JPY, THB…). Every posting keeps both its amount in the account's own currency and its ringgit amount at that day's rate, so the ledger still balances in ringgit. A database check keeps the two in the same sign.
- **Exchange rates** are stored as ringgit per unit, for each currency and day: added one at a time or pasted. The latest rate on or before a day is used.
- **The register of a foreign account:**
  - shows amounts and balances in its own currency
  - the entry form prefills the rate from the table and shows the ringgit equivalent
  - a transfer to an account in another currency asks for the amount in that currency
  - split lines are converted so that the ringgit total is exact
- **Values in ringgit.** A foreign account is valued at the latest exchange rate, for both cash and foreign shares. The difference from its book value is the currency revaluation, which appears in net worth and the reports.

**Quicken investment history**
- **The QIF importer now reads:**
  - the investment register (`!Type:Invst`): Buy/BuyX, Sell/SellX, Div/DivX, IntInc, ReinvDiv and the other reinvestments, ShrsIn/ShrsOut (a ShrsIn at no cost becomes a bonus issue), StkSplit, MiscExp, capital gain distributions, XIn/XOut and Cash
  - the security list (`!Type:Security`) and price history (`!Type:Prices`)
- **Cash movements pair with the bank side** of each transfer, so each is imported once.
- **Buys and sales use the amount Quicken recorded**, so the cost basis matches to the sen.
- **The review screen** shows each investment account's holdings after import (units and cost), with the choice of average cost or FIFO.
- **Undo** also removes the investment transactions and the securities the import created.

**Verification**
- 104 backend tests (8 new), covering:
  - average cost against hand-worked figures: a sale, dividend and bonus issue
  - FIFO, switching method, and a back-dated purchase
  - overselling, splits and deletes
  - foreign-currency accounts, transfers and register balances, and rules on foreign amounts
  - a USD investment with a dividend taxed at source, revalued at a new rate
- The synthetic 10-year Quicken file now includes a Rakuten Trade register:
  - 39 cash transfers in and 113 investment actions across 4 Bursa shares and a unit trust (buys with brokerage, dividends, reinvested distributions, sales, a 1-for-4 bonus recorded as a split, a bonus issue, a fee)
  - month-end prices
  - expected units, cost and cash at every year end, computed independently
- **After import, every year end matches** (units, cost to the sen, cash), and so does the market value at the end. All bank, card and loan balances still match at every year end.
- A browser walkthrough covered:
  - the holdings preview, the portfolio and a buy
  - pasted prices and exchange rates
  - a USD account with a ringgit transfer
  - dividends and gains, the dashboard, and the phone layout

---

## 15. Phase 6: what was built

**Reconciliation** (migration `0007`, `app/services/control.py`)
- **From the statement.** From an account's register, choose **Reconcile** and enter the statement's closing date and balance. A card or loan statement is entered as the amount owed.
- **Ticking.** Payments and deposits are listed side by side. Tick each one that is on the statement; ticking marks it cleared. Two shortcuts:
  - **Tick all up to the statement date.**
  - **Untick those after the statement date**, for items Quicken had already marked cleared.
- **Balancing.** The figures shown are the statement balance, the balance reconciled before, the cleared balance and the difference (✓ or ▲).
- **Finishing:**
  - At zero, finishing marks the ticked transactions reconciled (R), which locks their date and amount.
  - If a difference is left, **finish with an adjustment** books it to Uncategorised, dated on the statement.
  - **Finish later** keeps your ticks, and Cancel discards the reconciliation.
- **History and undo.** Earlier reconciliations are listed, and **undo the last one** returns its transactions to cleared.

**Period lock**
- **Settings › Lock the books:** nothing dated on or before the lock date can be added, edited, voided or deleted. That applies to manual entries, both kinds of import, investment transactions, and changing an investment account's cost method.
- **Unlock** when a correction is needed. Locking and unlocking are recorded in the audit log.

**Data check** (Reports › Data check) flags:
- any transaction that doesn't balance, or has fewer than two lines (re-checked, though the database prevents these)
- uncategorised transactions in the last 12 months, with links to their accounts
- possible duplicates: same account, date, amount, payee and memo
- accounts with open items and nothing reconciled in 60 days (entries reconciled in Quicken count)
- exchange rates and security prices more than a month old
- investment accounts with negative cash
- dates more than 60 days ahead

**Scheduled transactions**
- **Frequencies:** weekly, fortnightly, monthly, quarterly, half-yearly or yearly, with an optional end date.
- **Monthly and longer schedules keep their day of the month.** A schedule on the 31st falls on the last day of shorter months, including 29 February.
- **Two kinds:**
  - **Automatic:** recorded on its date when the app is opened, catching up any missed dates. The ones that fail (for example, a locked period) are reported.
  - **Reminder:** shown on the dashboard a set number of days ahead, with Record and Skip.
- **Repeat…** on any transaction in a register turns it into a schedule, splits and foreign amounts included. That is how to schedule a salary split with EPF, PCB and SOCSO.
- The **Scheduled** page lists every schedule, with Record next, Skip and edit.

**Verification**
- 113 backend tests (9 new), covering:
  - the lock across manual entry, investments and statement imports
  - a full reconciliation, including the date-order rule and finishing with an adjustment, undo and cancel
  - the data check
  - month-end anchoring, posting, skipping, catching up on automatic schedules with an end date, and repeating a transaction
- 12 frontend tests.
- A browser walkthrough on the imported 10-year sample:
  - reconciled Maybank Savings to 31 Oct 2026 (its later Quicken-cleared items were unticked, then it balanced to 0.00)
  - the data check
  - locked the books to 31 Oct 2026
  - a rent reminder, and the salary split repeated as an automatic schedule
  - the dashboard's coming-up card

## 16. Phase 7: what was built

The step-by-step guide for going live is **[docs/GO-LIVE.md](GO-LIVE.md)**. It is written to work with any provider that has a Singapore or Malaysia region.

**Private access by default**
- `.env.example` binds the web server to `127.0.0.1:8080`, so nothing is reachable from the internet. `tailscale serve` then gives it HTTPS at `https://finance.<tailnet>.ts.net`, for your own devices only.
- A public domain with Caddy's automatic certificate is still an option (described in `.env.example` and the guide).

**Server preparation** (`deploy/setup-server.sh`, Ubuntu 22.04/24.04)
- Malaysia time zone, updates and automatic security updates, swap on small servers.
- Docker, Tailscale, `age` and `rclone`, and a `finance` user.
- SSH by key only; a firewall that allows only SSH and Tailscale; fail2ban.
- `--tailscale-only-ssh` removes public SSH once Tailscale works.

**Hardened containers** (`docker-compose.yml`)
- The API runs with a read-only file system and a health check.
- No container can gain privileges, and logs are rotated (3 × 10 MB).
- The database has no published port.

**Backups** (`deploy/backup/`)
- **Nightly backup:** `pg_dump` at 02:00, kept 30 days on the server.
- **Off-site copy:**
  - Each dump is encrypted with your **age public key** and copied with rclone to any cloud storage: B2, R2, S3, Google Drive, OneDrive and others.
  - Copies are kept 30 days, plus one a month for 12 months.
  - The private key never goes on the server. An unencrypted upload is refused.
- **Monitoring:**
  - Each run writes a status file. **Settings › System** and the data check show the last backup, and warn when it is more than 36 hours old, when the off-site copy failed, or when there isn't one.
  - An optional healthchecks.io ping emails you if a night is missed.
- **Scripts:**
  - `scripts/restore-drill.sh` restores the newest backup (or an encrypted off-site one) into a throwaway database and checks the schema, sign-in account, transactions and that every entry balances.
  - `scripts/restore.sh` restores for real, encrypted files included, after backing up the current data.
  - `scripts/offsite.sh` lists or fetches off-site copies.

**Updates and recovery**
- `deploy/update.sh` takes a backup, pulls, rebuilds and waits for the app to answer.
- Console commands: `reset-2fa` (lost phone) and the new `reset-password`.
- The guide's troubleshooting table covers a lost phone, a forgotten password, a bad update, a lost server and a full disk.

**Checks in CI**
- The backup image is built and its tools checked.
- `docker compose config` validates the compose file.
- ShellCheck runs on every script.

**Verification**
- 115 backend tests (2 new: backup status, and password reset from the console).
- 12 frontend tests.
- The backup loop was run against a real database:
  - With a remote and a key: the copy is age-encrypted and decrypts to the same bytes.
  - With no key: the upload is refused.
  - With no remote: the status shows "off".
- A full stack test:
  - The ports were bound to 127.0.0.1 only, and the API's file system was read-only.
  - The 10-year sample restored (10,551 transactions).
  - The restore drill passed on a fresh backup and failed, as it should, on an empty one.
  - `reset-2fa` worked.
  - The Settings › System card showed the version, the database size and the backup warning.
- The backup image itself could not be built in the development sandbox (its package mirror was blocked). CI builds it.

**Important:** the two-factor secret is encrypted with `ENCRYPTION_KEY`. Keep that key, with the age private key, in your password manager. A backup restored on a new server with a different key needs `reset-2fa`.

## 17. Automatic prices and the day's change (12 Dec 2026)

Asked for after Phase 7: track how the shares move each day without entering prices by hand.

**Price feed** (`app/services/prices.py`, migration `0008`)
- **Quote symbols.** Each security can have a quote symbol: a Bursa share is its stock code + `.KL` (1155.KL), a US share its ticker, Singapore `.SI`, Hong Kong `.HK`, London `.L`.
  - Suggestions come from the stock code, or from the short name for about 40 well-known Bursa stocks, as Quicken often holds MAYBANK rather than 1155.
  - **Use suggested quote symbols** applies them all at once.
- **What gets fetched.** Daily closing prices for every security with a quote symbol, and daily ringgit rates for every foreign currency in use (`USDMYR=X`).
  - The first update fetches a year of history. After that, each update re-fetches the last week to fill any gaps.
  - Only closing prices are stored. A day whose trading session hasn't closed yet is left out, including when **Update now** is pressed during trading hours; it is picked up at the next update after the close.
- **The feed.** It is Yahoo Finance's public chart data: free, no key, and covering Bursa, the US, SGX, HKEX and London.
  - It is unofficial, so it may change. If it does, entering and pasting prices still works.
  - Unit trusts have no feed and stay manual.
- **Safeguards:**
  - Requests are spaced at least half a second apart.
  - One update runs at a time (database lock).
  - A symbol whose feed currency differs from the security's is refused.
  - One failed symbol doesn't stop the rest.
- **Schedule.** The API runs it at 07:30 and 18:00 Malaysia time (`PRICE_UPDATE_TIMES`), after the US and Bursa closes.
  - After a restart, it catches up if a run was missed.
  - **Update now** runs it by hand.
  - The last run, and any symbol that failed and why, are shown on the Investments page.

**The day's change**
- **Portfolio.** Each holding shows its change since the previous price, in money and per cent. Each account and the whole portfolio (in RM) show a total.
  - Only prices from the last five days count, so a unit trust priced weeks ago doesn't show an old move as today's.
- **Dashboard.** It shows the latest day's change for the portfolio and its biggest movers.

**Verification**
- 121 backend tests (6 new). They cover reading the feed's data (including prices quoted in pence), suggestions, saving prices and rates, the day's change in ringgit across a US account, a failing symbol, the update endpoint, and the schedule.
- A browser check on the 10-year sample:
  - The real feed couldn't be reached from the development sandbox. The page reported each symbol's error correctly.
  - A simulated feed then filled a year of prices, and the portfolio, dashboard and security screens showed the day's change.

## 18. Phase 8: what was built

**Loans** (`app/services/loans.py`, migration `0009`, Loans page)
- **Loan terms per account.** Each loan, home loan, hire-purchase or study-loan account can have terms: amount, rate, term, first instalment, the bank's stated instalment (optional), the account it is paid from and the interest category.
- **Two methods, as Malaysian lenders use them:**
  - **Reducing balance:** home and personal loans. Interest is charged on what is still owed, at monthly rest (rate ÷ 12) or daily rest (balance × rate × days ÷ 365, which most home loans use).
  - **Flat rate:** hire purchase under the Hire-Purchase Act 1967, and PTPTN. Total interest = amount × rate × years, spread by the **Rule of 78**, which also gives the early-settlement rebate.
- **Schedules:**
  - The original schedule, and a projection from what is owed now.
  - Payoff date, interest paid (in total and this year) and interest still to pay.
  - For flat-rate loans, an estimate of the settlement amount today.
- **Instalments.**
  - **Record an instalment** splits it into principal and interest from the actual balance, so extra payments are reflected.
  - The next instalment is the one after the last paid, so an overdue month shows as due.
- **Rate changes** (after an OPR change) either keep the end date or take the bank's new instalment.
- **What-if:** extra each month or a one-off payment, with the months and interest saved.
- **Schedule:** a loan can go on the scheduled transactions (reminder or automatic). Each instalment is split when it is recorded.

**Receipts** (`app/services/receipts.py`, migration `0010`, Receipts page)
- **Storage.**
  - Photos and PDFs are stored in the database, so the nightly encrypted, off-site backup includes them.
  - Photos are shrunk to about 2000 px in the browser before upload.
  - Only JPEG, PNG, WebP and PDF are accepted (checked by their content), up to 10 MB.
  - Files are served with `nosniff` and, for images, a sandboxing CSP.
- **Reading.**
  - Tesseract (English and Malay) reads photos **on the server**: receipts are never sent to an outside service. PDF e-receipts are read from their own text.
  - The reader finds the merchant (an existing payee first), the date (day first, in English or Malay month names) and the total (grand total, amount due, JUMLAH…; never the subtotal, tax, cash or change).
- **Inbox:**
  - unsorted receipts with the transactions of the same amount within 4 days, to attach with one click;
  - or **New transaction** prefilled from the receipt, with the payee's usual category.
- **On transactions:** a Receipts box in the transaction form, and a paperclip in the register.

**Phone app (PWA)**
- **Installable** from the browser, with a manifest and icons. A service worker caches only the app itself, never data from `/api`.
- **Capture** page: a big *Photo of receipt* button (the camera opens) or *Type it in*. The last account used is remembered.
- **Offline:** the app opens without signal. Entries and their photos wait on the phone (IndexedDB) and are sent when it reconnects. Signing out clears what the device kept for this.

**PDF statements** (`app/services/pdf_statement.py`)
- **Reading.** The text is read with its layout (pdfminer). Lines that start with a date and carry amounts become rows, and wrapped descriptions are joined.
- **Money in or out** comes from, in order:
  1. the printed sign: `+`/`-`, `CR`/`DR`, brackets;
  2. the change in the running balance;
  3. the column the amount sits in, learnt from rows already settled.

  Plain amounts on a card statement are charges. Anything left is marked as guessed.
- **Dates without a year** (`02 DEC`, `02/12`) take it from the statement date, rolling back across the new year.
- **Checks and privacy.**
  - Rows are checked against the statement's opening and closing balance, and the result is shown in green or as a warning.
  - Password-protected e-statements are opened with the password given at upload. Neither the PDF nor the password is stored, only the rows.
- **Same pipeline.** The rows go through the same review, duplicate check, rules, transfer matching and undo as CSV statements.

**Verification**
- 140 backend tests (25 new), covering:
  - loan maths checked against the annuity formula and the Rule of 78
  - instalment splits, rate changes, hire purchase, what-if and loan schedules
  - receipt parsing of supermarket, petrol and hawker receipts, plus a real Tesseract read of a generated photo
  - upload checks and linking
  - three PDF statement layouts (signed amounts, debit and credit columns, a card statement without years), a password-protected PDF and a non-statement
- A browser walkthrough on the 10-year sample:
  - the housing loan was set up from its register, and the December instalment was split and recorded;
  - three receipts were read correctly (supermarket, petrol, electricity bill PDF), one attached to its card transaction and one turned into a transaction;
  - the phone app was installed and tested on an emulated iPhone: photo capture, an entry made offline and sent on reconnecting;
  - a password-protected PDF statement was imported with its balance check passing.

## 19. Phase 9: what was built (13 Dec 2026)

Chosen after Phase 8: a tax-season pack, a retirement and goal forecast, subscription and spending insights, and reminders and alerts.

**Tax-season pack** (`app/services/tax.py`)
- **Receipts per claim.** The tax relief report shows which claims have a receipt: per relief ("3/5" or "✓ all"), and in total with a progress bar. Each claim without one has an **Attach** button.
- **Download all (ZIP)** for a year of assessment:
  - one folder per relief, with files named by date, payee and amount;
  - `summary.csv` listing every transaction and its receipt file, with MISSING where there is none;
  - a README that notes LHDN's 7-year record keeping.

**Retirement and goal forecast** (`app/services/forecast.py`, Retirement & goals page)
- **The pace** comes from the last 12 months: income and spending, EPF contributions (including those inside salary splits), loan principal repaid, and the savings left after these.
- **The projection runs year by year:**
  - EPF, investments and cash grow at their expected rates.
  - Contributions rise with salary.
  - Loans follow their own schedules; once a loan is paid off, its principal becomes savings.
  - Property is included in net worth.
- **In retirement,** spending is drawn from cash, then investments, then EPF. It shows how long the money lasts, any shortfall, and the extra monthly saving that would make it last (found by bisection).
- **EPF at 55** is compared with KWSP's retirement savings benchmarks (editable defaults: Basic RM 390k, Adequate RM 650k, Enhanced RM 1.3m).
- **Display:** amounts in today's or future ringgit; assumptions saved, with what-ifs without saving.
- **Savings goals:** the last 6 months' pace, the projected date, and on track or behind.

**Insights** (`app/services/insights.py`, Insights page)
- **Recurring charges:** the same payee and category at a steady interval, at least three times.
  - Typical amount, yearly cost and next date.
  - **Price rises:** a step up from a steady amount.
  - Bills that vary; ones that seem to have stopped; ones not seen yet.
  - Salary deductions and loan instalments are left out.
- **Spending changes:** a month against the three before, by category and payee; unusually large payments (3× that payee's median); new payees.

**Reminders and alerts** (`app/services/alerts.py`, migration `0011`, the bell, Settings › Alerts)
- **What it watches:** checks run every 15 minutes (`ALERT_CHECK_MINUTES`) and record each event once:
  - bills and instalments due, and recurring charges expected
  - budgets at 90% and 100% (categories with their own budget)
  - payments over an amount, and unusual ones
  - price rises
  - low bank balances (off by default)
  - a failing backup or price update
- **Delivery:**
  - **Web Push** to each device where it's turned on: the installed app on Android, iOS 16.4+, Windows and Mac. The keys are made on the server; payloads are encrypted end to end; unsubscribed devices are forgotten.
  - Optionally by **email** over SMTP, set in `.env`.
  - **Quiet hours** (22:00 to 08:00 by default) hold alerts until morning.
  - Everything also shows in the bell, with an unread count.

**Verification**
- 151 backend tests (11 new): tax receipt counts and the ZIP; the forecast pace and a flat projection checked by hand, money running out and the extra saving that fixes it, and goal pace; subscriptions (monthly, yearly, varying, stopped, a price rise, salary deductions and loans excluded) and spending changes; alerts found once, a new level re-alerting, quiet hours, push and email delivery (simulated) and a test alert.
- A browser walkthrough on the 10-year sample of the tax page (a receipt attached, ZIP downloaded), the forecast, both insights tabs, the bell and the alert settings.
- Push delivery to a real phone, and email, need the server. They can't be reached from the development sandbox.

## 20. Commute: SimplyGo trips (13 Dec 2026)

Asked for after Phase 9: bring in the daily commute fares tracked in the SimplyGo app (a stored-value SimplyGo / EZ-Link card).

- **Why screenshots.** SimplyGo has no export or public interface. The options were screenshots read on the server, an automatic login through an unofficial, reverse-engineered interface (the server would keep the SimplyGo password), or bank statements only (no help for a stored-value card). Screenshots were chosen.
- **Reading** (`app/services/commute.py`):
  - The history screens are read with the same on-server Tesseract OCR as receipts.
  - The reader is tolerant of layout. It finds day headings (`Thu, 11 Dec 2026`, `11/12/2026`, `Today`, `Yesterday`, `28 Dec` without a year), and entries by mode (Bus 190, MRT, LRT) or top-up wording.
  - In each entry it finds the fare (`$1.28`, `S$`, `SGD`; amounts are never mistaken for times), the time and the route (`A > B`, `A → B`, `A to B`).
  - Card balance lines are noticed.
- **Review.** What was read is shown for checking before anything is recorded:
  - Trips already recorded are marked and can't be ticked.
  - Routes can be corrected.
  - The card balance SimplyGo shows is compared with what the app will show after recording.
- **Recording:**
  - Fares go into the SimplyGo card account in SGD, at the day's rate from the exchange-rate table (fetched daily by the price feed). They are recorded as one transaction a day, with the trips in the memo, or one per trip.
  - Top-ups are transfers from the chosen account.
  - Each trip is kept with its time, mode and route (migration `0012`) and fingerprinted, so overlapping screenshots never record a trip twice.
- **Report** (Commute page):
  - this month's fares in S$ and RM, trips, the average fare and the card balance;
  - six months by month, by mode and by most frequent route;
  - recent trips;
  - a reminder when the last screenshot is more than two weeks old, since SimplyGo keeps 180 days.
- **Verification:**
  - 4 new tests: a history screen as text, relative dates and dates without a year, a generated screenshot read by Tesseract and recorded (SGD amounts, ringgit at the day's rate, the top-up from a ringgit account, nothing recorded twice, the report), and a missing exchange rate.
  - A browser walkthrough: set-up, a screenshot uploaded and reviewed, trips recorded, the report.
  - The real SimplyGo app's layout can only be checked with your own screenshots. If a screen reads poorly, a sample with the details changed lets the reader be tuned.
