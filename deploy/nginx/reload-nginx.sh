#!/bin/sh
# certbot deploy hook: reloads Nginx after a certificate renewal (SR-12).
# Installed as /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh.
set -e
/usr/sbin/nginx -t -q
/usr/bin/systemctl reload nginx
