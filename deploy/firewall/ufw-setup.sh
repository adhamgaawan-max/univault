#!/usr/bin/env bash
# Host firewall (SR-20). Run once on the server: sudo bash deploy/firewall/ufw-setup.sh
# Second layer behind the Azure NSG: only 22, 80 and 443 are allowed in. SSH is limited to the admin IP by the NSG and is key-only.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo." >&2
    exit 1
fi

# block everything coming in, allow everything going out
ufw default deny incoming
ufw default allow outgoing

# SSH: the Azure NSG only lets the admin's current IP through, and sshd is key-only with Fail2ban.
# The IP filter is kept in one place (the NSG) because a home IP address changes often.
ufw allow 22/tcp comment 'SSH - filtered to the admin IP by the Azure NSG; key-only login'

# public web ports
ufw allow 80/tcp  comment 'HTTP - redirect to HTTPS + ACME (SR-20)'
ufw allow 443/tcp comment 'HTTPS (SR-20)'

# log blocked packets (rate-limited) to /var/log/ufw.log
ufw logging low

ufw --force enable
ufw status verbose
