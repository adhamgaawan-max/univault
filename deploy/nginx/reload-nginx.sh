#!/bin/sh
# =============================================================================
# UniVault - certbot deploy hook: reload Nginx after a certificate renewal
#
# Goes on the server as:  /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
#   (root:root, mode 755)
# Implements: SR-12 (renewed certificates are picked up automatically).
#
# certbot (via the certbot.timer systemd timer installed by the Ubuntu package)
# runs every hook in renewal-hooks/deploy/ after a SUCCESSFUL renewal.
# =============================================================================
set -e
/usr/sbin/nginx -t -q
/usr/bin/systemctl reload nginx
