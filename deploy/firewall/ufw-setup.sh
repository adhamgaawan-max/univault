#!/usr/bin/env bash
# =============================================================================
# UniVault - host firewall (UFW) setup
#
# Run on the server (it is a script, not a config file - nothing is copied):
#   sudo bash /srv/univault/app/deploy/firewall/ufw-setup.sh ADMIN_IP
#   e.g. sudo bash .../ufw-setup.sh 203.0.113.25
# Implements: SR-20 (only 80 and 443 public; SSH 22 only from the admin IP).
#
# This is the SECOND firewall layer. The first is the Azure Network Security
# Group (see firewall/azure-nsg-rules.sh). Both should allow the same things.
#
# WARNING: if ADMIN_IP is wrong you will lock yourself out of SSH. Find your
# current public IP from your own machine first (e.g. search "what is my ip",
# or run:  curl https://ifconfig.me ). If you do get locked out, use
# Azure portal -> your VM -> Help -> Serial console, log in, and run
# "sudo ufw allow from <new-ip> to any port 22 proto tcp".
# Home broadband IPs can change - update both UFW and the NSG if that happens.
# =============================================================================
set -euo pipefail

ADMIN_IP="${1:-}"

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo." >&2
    exit 1
fi
if [[ -z "${ADMIN_IP}" || "${ADMIN_IP}" == "ADMIN_IP" ]]; then
    echo "Usage: sudo bash $0 <your-public-admin-IP>" >&2
    exit 2
fi
# Basic sanity check (IPv4 address or IPv4 CIDR). Adjust if you use IPv6.
if ! [[ "${ADMIN_IP}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?$ ]]; then
    echo "'${ADMIN_IP}' does not look like an IPv4 address." >&2
    exit 2
fi

# Default policy: block everything coming in, allow everything going out.
ufw default deny incoming
ufw default allow outgoing

# Remove any "SSH from anywhere" rules that may already exist (ignore errors).
ufw delete allow 22/tcp  >/dev/null 2>&1 || true
ufw delete allow 22      >/dev/null 2>&1 || true
ufw delete allow OpenSSH >/dev/null 2>&1 || true

# SSH only from the administrator's IP - added BEFORE enabling the firewall.
ufw allow from "${ADMIN_IP}" to any port 22 proto tcp comment 'SSH - admin IP only (SR-20)'

# Public web ports.
ufw allow 80/tcp  comment 'HTTP - redirect to HTTPS + ACME (SR-20)'
ufw allow 443/tcp comment 'HTTPS (SR-20)'

# Log blocked packets (rate-limited) to /var/log/ufw.log - useful evidence.
ufw logging low

ufw --force enable
ufw status verbose
