#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 (or 22.04) server for the app. Run as root:
#   sudo bash deploy/setup-server.sh
# Later, once Tailscale is connected on the server and your devices, close public SSH:
#   sudo bash deploy/setup-server.sh --tailscale-only-ssh
#
# What it does (safe to run again):
#   time zone Asia/Kuala_Lumpur; system updates and automatic security updates; 2 GB swap
#   on small servers; Docker Engine and the Compose plugin (from Docker's own repository);
#   Tailscale; a "finance" user that runs the app; SSH with keys only; a firewall that
#   allows nothing in except SSH and Tailscale; fail2ban against SSH guessing.
set -euo pipefail

APP_USER="${APP_USER:-finance}"
APP_DIR="${APP_DIR:-/opt/finance}"

step() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[[ ${EUID} -eq 0 ]] || die "run as root: sudo bash $0"
# shellcheck disable=SC1091
. /etc/os-release
[[ ${ID} == ubuntu ]] || die "this script is for Ubuntu (found ${ID})"

if [[ ${1:-} == --tailscale-only-ssh ]]; then
  tailscale status >/dev/null 2>&1 || die "Tailscale is not connected yet: run 'tailscale up' first"
  step "Closing public SSH: SSH now only over Tailscale"
  ufw allow in on tailscale0
  ufw --force delete allow OpenSSH || true
  ufw status verbose
  echo "Done. Connect with: ssh ${APP_USER}@<server's Tailscale name>"
  exit 0
fi

step "Time zone"
timedatectl set-timezone Asia/Kuala_Lumpur

step "System updates"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get -yq upgrade
apt-get -yq install ca-certificates curl gnupg git ufw fail2ban unattended-upgrades age rclone

step "Automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
CONF

step "Swap (small servers only)"
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [[ $(swapon --show | wc -l) -eq 0 && ${mem_mb} -lt 4096 ]]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "2 GB swap added"
else
  echo "not needed"
fi

step "Docker Engine and Compose (Docker's apt repository)"
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get -yq install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
docker compose version

step "Tailscale"
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
systemctl enable --now tailscaled

step "App user ${APP_USER} and folder ${APP_DIR}"
id "${APP_USER}" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "${APP_USER}"
usermod -aG docker "${APP_USER}"
install -d -o "${APP_USER}" -g "${APP_USER}" -m 750 "${APP_DIR}"
# Let the app user log in with the same SSH keys as the account running this script.
keys=""
for f in /root/.ssh/authorized_keys "/home/${SUDO_USER:-none}/.ssh/authorized_keys"; do
  [[ -s ${f} ]] && keys="${f}" && break
done
if [[ -n ${keys} ]]; then
  install -d -o "${APP_USER}" -g "${APP_USER}" -m 700 "/home/${APP_USER}/.ssh"
  install -o "${APP_USER}" -g "${APP_USER}" -m 600 "${keys}" "/home/${APP_USER}/.ssh/authorized_keys"
fi

step "SSH: keys only, no root password login"
if [[ -n ${keys} ]]; then
  cat > /etc/ssh/sshd_config.d/10-finance.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
  systemctl reload ssh 2>/dev/null || systemctl reload sshd
else
  echo "WARNING: no SSH key found, so password login was left on. Add your key, then run again."
fi

step "Firewall: nothing in except SSH and Tailscale"
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow in on tailscale0
ufw allow 41641/udp  # Tailscale direct connections
ufw --force enable
ufw status verbose

step "fail2ban (SSH)"
systemctl enable --now fail2ban

cat <<NEXT

Server ready. Next (see docs/GO-LIVE.md):
  1. sudo tailscale up            (log in with the link it prints)
  2. sudo -iu ${APP_USER}
     git clone <your repository URL> ${APP_DIR} && cd ${APP_DIR}
     cp .env.example .env && nano .env
  3. docker compose up -d --build
  4. sudo tailscale serve --bg 8080
  5. sudo bash ${APP_DIR}/deploy/setup-server.sh --tailscale-only-ssh
NEXT
