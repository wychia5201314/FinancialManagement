# Going live: from Quicken to your own server

This guide takes you from nothing to the app running on a small cloud server that only
your own devices can reach. It ends with a one-month parallel run beside Quicken before
Quicken is retired.

**Time needed:** about 2 hours for steps 1 to 7, then 15 minutes a week for a month.

**What you'll end up with:**
- the app at `https://finance.<your-tailnet>.ts.net`, reachable only from your own Windows PC, Mac and phone, with no ports open to the internet;
- a backup every night on the server (30 days kept), and an encrypted copy in cloud storage (30 daily and 12 monthly) that neither the storage provider nor anyone with the server can read;
- a quarterly restore drill to prove the backups work.

**Keep these in your password manager as you go** (you'll need them to recover):

| What | Created in | Why it matters |
|---|---|---|
| App password and recovery codes | Step 5 | Signing in; recovery codes if your phone is lost |
| `ENCRYPTION_KEY` from `.env` | Step 4 | Your two-factor secret is encrypted with it. A backup restored on a new server needs the same key, or two-factor must be set up again (`reset-2fa`) |
| `POSTGRES_PASSWORD` from `.env` | Step 4 | Database password |
| The age **private** key (`age-key.txt`) | Step 6 | The only way to open the off-site backups. Also print it and keep it with your important papers |
| Storage account login | Step 6 | Where the off-site backups are |

---

## 1. Rent a server

Any provider with a **Singapore** or **Malaysia** region works. Low latency from Malaysia,
and your data stays in the region. Choose:

- **Ubuntu 24.04 LTS**
- **2 vCPU, 4 GB RAM, 40 GB+ SSD** (2 GB RAM also works; the setup adds swap)
- **Your SSH public key** for login (not a password)
- **Backups or snapshots of the whole server** if the provider offers them cheaply: a second safety net

| Provider | Region | Notes |
|---|---|---|
| DigitalOcean | Singapore (SGP1) | Simple; "Droplet". Weekly backups are an option |
| Vultr | Singapore | Simple; hourly billing |
| Akamai (Linode) | Singapore | Simple |
| AWS Lightsail | Singapore | Fixed monthly price |
| AWS EC2 | Malaysia (ap-southeast-5) | Data in Malaysia; more to set up |
| Hetzner | Singapore | Low cost |

Expect roughly US$12 to 24 a month for the server; check current prices. Note the
server's public IP address.

> No SSH key yet? On Windows or Mac open a terminal and run `ssh-keygen -t ed25519`, then
> give the provider the contents of `~/.ssh/id_ed25519.pub`.

## 2. Prepare the server

Sign in once over the public address and run the setup script from this repository:

```bash
ssh root@<server IP>
```

```bash
git clone https://github.com/wychia5201314/FinancialManagement.git /tmp/fm && bash /tmp/fm/deploy/setup-server.sh
```

The repository is private, so `git clone` will ask for a username and token. If you'd
rather not, copy the script with `scp deploy/setup-server.sh root@<server IP>:` and run
`bash setup-server.sh`.

The script:
- sets the time zone to Malaysia
- installs updates and switches on automatic security updates
- installs Docker, Tailscale, `age` and `rclone`
- creates a `finance` user to run the app
- sets SSH to keys only
- turns on a firewall that lets in only SSH and Tailscale, and `fail2ban`

It is safe to run again.

## 3. Private access with Tailscale

[Tailscale](https://tailscale.com) joins your devices into a private network. The app is
reachable only from devices you've added, from anywhere, with nothing open to the internet.

1. Create a free Tailscale account (Google, Microsoft or Apple sign-in), and install Tailscale on your **Windows PC**, your **Mac** and your **phone**.
2. On the server:

   ```bash
   sudo tailscale up --hostname finance
   ```

   Open the link it prints and approve the server.
3. In the Tailscale admin console:
   - **DNS** page: make sure **MagicDNS** and **HTTPS certificates** are on.
   - **Machines** page: open the server's menu and choose **Disable key expiry**, so the server stays connected.

## 4. Install and start the app

As the `finance` user, on the server:

```bash
sudo -iu finance
```

```bash
git clone https://github.com/wychia5201314/FinancialManagement.git /opt/finance && cd /opt/finance
```

For updates without typing a token, add a read-only deploy key:
1. Run `ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519`.
2. Add `~/.ssh/id_ed25519.pub` under GitHub › repository › Settings › Deploy keys.
3. Run `git remote set-url origin git@github.com:wychia5201314/FinancialManagement.git`.

Create the settings file:

```bash
cp .env.example .env && sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -base64 32 | tr -d '/+=')|; s|^ENCRYPTION_KEY=.*|ENCRYPTION_KEY=$(sh scripts/generate-key.sh)|" .env
```

The defaults in `.env` are already right for Tailscale:
- `SITE_ADDRESS=:80`
- `BIND_ADDRESS=127.0.0.1`
- `HTTP_PORT=8080`

**Copy `POSTGRES_PASSWORD` and `ENCRYPTION_KEY` into your password manager now:**

```bash
grep -E '^(POSTGRES_PASSWORD|ENCRYPTION_KEY)=' .env
```

Start everything (the first build takes a few minutes):

```bash
deploy/update.sh --no-pull
```

Give it HTTPS on your private network. From now on, `https://finance.<your-tailnet>.ts.net` works on your devices:

```bash
sudo tailscale serve --bg 8080
```

Close public SSH, so SSH also only works over Tailscale:

```bash
sudo bash /opt/finance/deploy/setup-server.sh --tailscale-only-ssh
```

From now on connect with `ssh finance@finance` (the Tailscale name).

> **A public domain instead?** If you'd rather not use Tailscale, set
> `SITE_ADDRESS=finance.example.com`, `BIND_ADDRESS=0.0.0.0`, `HTTP_PORT=80` and
> `HTTPS_PORT=443` in `.env`, point the domain's DNS at the server, and open ports 80 and
> 443 with `sudo ufw allow 80,443/tcp`. Caddy gets the certificate itself. The app then
> faces the internet, protected by your password and two-factor; Tailscale is safer.

## 5. Your account and two-factor

```bash
docker compose exec api python -m app.cli create-user <your-username>
```

1. Open `https://finance.<your-tailnet>.ts.net` on your PC.
2. Sign in, scan the QR code with an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password…), and **save the recovery codes** in your password manager.
3. Sign in on the Mac and the phone too. It is the same app and the same data on every device.
4. **On the phone, install it as an app:**
   - iPhone (Safari): Share › **Add to Home Screen**.
   - Android (Chrome): menu › **Install app**.

   It opens full screen. **Capture** is there for photographing receipts or noting spending on the go. Entries made without signal wait on the phone and are sent when it reconnects.
5. **Turn on alerts on each device:** Settings › Alerts › **Turn on for this device**, and allow notifications. On iPhone this works in the installed app (iOS 16.4 or later). Press **Send a test alert** to check.
   - For email alerts as well, add an SMTP account to `.env` (with Gmail: an app password, `SMTP_HOST=smtp.gmail.com`), set `ALERT_EMAIL_TO`, then run `deploy/update.sh --no-pull`.

## 6. Encrypted off-site backups

Each night the server keeps a backup for 30 days. Now add a copy somewhere else, encrypted
before it leaves the server.

**a. Make your backup key, on your own computer** (not the server):

- Windows: `winget install FiloSottile.age`
- Mac: `brew install age`

```bash
age-keygen -o age-key.txt
```

It prints `Public key: age1…`.

- **Keep `age-key.txt` safe:** password manager and a printed copy. Without it, the off-site backups can't be opened.
- **Don't put the private key on the server.** The server only needs the *public* key.

**b. Choose storage.** Any of these work with rclone:
- **Backblaze B2:** S3-compatible, very cheap.
- **Cloudflare R2.**
- **AWS S3:** a Singapore or Malaysia region.
- **Google Drive** or **OneDrive**, if you'd rather use an account you already pay for.

Create a bucket or folder named e.g. `finance-backups`.

**c. Connect it, on the server:**

```bash
cd /opt/finance && rclone config --config deploy/offsite/rclone.conf
```

1. Choose **n** (new remote) and name it e.g. `b2`.
2. Pick the storage type and enter the keys the provider gave you.
3. For Google Drive or OneDrive, answer **n** to "auto config" and follow the instructions to authorise from your PC.

Then edit `.env`:

```
OFFSITE_REMOTE=b2:finance-backups
AGE_RECIPIENT=age1...your public key...
```

Run a backup now and check it arrived:

```bash
docker compose up -d backup && docker compose run --rm -e BACKUP_ONCE=1 backup && scripts/offsite.sh list
```

The app's **Settings › System** should now show "off-site copy: encrypted and stored".

**d. Optional: be told if backups stop.**
1. Create a free check at [healthchecks.io](https://healthchecks.io) (period 1 day, grace 1 day).
2. Put its URL in `.env` as `HEALTHCHECK_URL=`.
3. Run `docker compose up -d backup`.

You'll get an email if a night is missed or a backup fails.

## 7. Prove the backups restore

Run the restore drill now, then every quarter (put it in your calendar):

```bash
scripts/restore-drill.sh
```

It restores the newest backup into a temporary database, beside the live one without
touching it, and checks that every transaction balances.

Test an off-site copy too:
1. Run `scripts/offsite.sh fetch <file>` with a name from `scripts/offsite.sh list`.
2. Copy `age-key.txt` to the server temporarily and run `AGE_KEY=age-key.txt scripts/restore-drill.sh backups/<file>.age`.
3. Then delete the key from the server again: `shred -u age-key.txt`.

## 8. Bring your Quicken data across

1. **In Quicken:** make sure every account is reconciled to its latest statement.
2. **Export:** choose File › Export › QIF File, **All accounts**, all dates. Tick Transactions, Account list, Category list, Classes and Security list.
3. **Import:** in the app, go to **Import › Quicken (QIF)** and review the mapping, then import. See the README's "Moving your Quicken data across".
4. **Check every account at every year-end** on the check screen against Quicken's Account Balances report. For investments, compare units and cost basis with Quicken's Portfolio view; choose FIFO on the review screen if Quicken used it.
5. **When everything agrees:** go to **Settings › Lock the books** and lock up to the last year-end you checked.
6. **Turn on automatic prices:**
   1. Go to **Investments › Securities & prices** and press **Use suggested quote symbols**.
   2. Give each remaining share or ETF its quote symbol by hand. A Bursa share is its stock code + `.KL` (1155.KL for Maybank), a US share its ticker (AAPL), a Singapore share its code + `.SI` (D05.SI).
   3. Press **Update now**. The first update fetches a year of daily prices.
   4. From then on, prices and exchange rates update by themselves at 07:30 and 18:00 Malaysia time (`PRICE_UPDATE_TIMES` in `.env`).
   5. Unit trusts have no market feed, so keep entering or pasting their prices.

## 9. One month in parallel

For one month, keep both:

| When | Do |
|---|---|
| Every day | Enter transactions in **both** Quicken and the app (or import the bank's CSV into the app) |
| Every week | Compare each account's balance in both; they should match to the sen. Look at **Reports › Data check** |
| Month end | Reconcile every account to its statement **in the app** (Reconcile button in each register). Compare the month's Income & expense report with Quicken's |

**When the month agrees:**
1. Lock the books to that month-end.
2. Make a final QIF export and a Quicken backup (`.QDF`).
3. Store both (zipped) with your off-site backups or in your password manager's file storage. Keep them for 7 years for LHDN records.
4. Stop using Quicken.

## 10. Looking after it

| How often | What |
|---|---|
| Automatic | Security updates (the server), nightly backups and the off-site copy, scheduled transactions, share prices and exchange rates (twice a day) |
| Weekly | **Receipts**: sort what is waiting (attach to the matching transaction or create one) |
| Monthly | Import each statement (CSV or the PDF e-statement); reconcile each account; record loan instalments (or let their schedules do it); lock the month in Settings |
| When the bank changes its rate | **Loans** › the loan › add the rate change from the bank's letter |
| Quarterly | `scripts/restore-drill.sh` |
| When a new version is ready | `cd /opt/finance && deploy/update.sh`: it backs up first, then updates and checks the app is up |
| Each January | Reports › Tax reliefs: **Start YA** for the new year and adjust the caps the Budget changed |
| Before e-Filing (March to April) | Reports › Tax reliefs: attach any missing receipts, then **Download all (ZIP)** and keep it with your records for 7 years |
| Twice a year | **Retirement & goals**: update the assumptions (EPF dividend, salary) and check you're on track; **Insights**: cancel subscriptions you no longer use |

**Server reboots** for kernel updates: Docker restarts the app by itself. To reboot by hand, run `sudo reboot`.

## 11. If something goes wrong

| Problem | What to do |
|---|---|
| Page won't load | On the PC, is Tailscale connected? Then on the server: `cd /opt/finance && docker compose ps` and `docker compose logs --tail 50 api` |
| Lost your phone (two-factor) | Sign in with a **recovery code**, then Settings › new codes. No codes left: on the server, `docker compose exec api python -m app.cli reset-2fa <username>`, then sign in and set up two-factor again |
| Forgot the password | On the server: `docker compose exec api python -m app.cli reset-password <username>`. Two-factor stays as it was |
| Wrong change in the data | Look at the register's history in the audit log, or restore last night's backup: `scripts/restore.sh backups/<file>.dump`. It backs up the current data first, so this can be undone |
| Update went wrong | `git log --oneline` to find the previous version, `git checkout <it>`, `deploy/update.sh --no-pull`. If its database changes must be undone too, restore the backup `deploy/update.sh` took before updating |
| Server lost entirely | Rent a new one and do steps 2 to 4 with **the same `ENCRYPTION_KEY` and `POSTGRES_PASSWORD`** from your password manager. Then `scripts/offsite.sh fetch <newest file>` and `AGE_KEY=age-key.txt scripts/restore.sh backups/<file>.age` |
| A price stops updating | Investments shows which symbol failed and why. Check its quote symbol (a company that changed its code, or a delisting). If every symbol fails, the price feed itself may have changed: enter prices by hand meanwhile and ask for help |
| Disk getting full | `df -h`. Old backups are removed after 30 days (`BACKUP_KEEP_DAYS` in `.env`); `docker system prune` clears old images |

**Data protection.** Your data is on an encrypted connection between your devices
(Tailscale) and the server, the database is reachable only from inside the server, and
off-site backups are encrypted with a key only you hold. Choosing a Singapore or Malaysia
region keeps it close to home.
