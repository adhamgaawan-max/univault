#!/usr/bin/env bash
# =============================================================================
# UniVault - install ModSecurity v3 for Nginx + OWASP Core Rule Set 4
#
# Run on the server (from the cloned repo):
#   sudo bash /srv/univault/app/deploy/modsecurity/install-modsecurity-crs.sh
#   (optional: sudo CRS_VERSION=4.x.y bash .../install-modsecurity-crs.sh)
# Installs to: /etc/nginx/modsec/ (modsecurity.conf, main.conf, overrides,
#              coreruleset-<version>/ + "coreruleset" symlink),
#              /var/log/modsecurity/, /etc/logrotate.d/modsecurity,
#              /usr/local/sbin/waf-mode
# Implements: WAF requirement (ModSecurity v3 + OWASP CRS 4, blocking mode).
#
# What it does NOT do: enable ModSecurity in a site. That is done by the
# "modsecurity on;" lines in /etc/nginx/sites-available/univault. After running
# this script, install that site config and run: sudo nginx -t
#
# CRS version: CHECK https://github.com/coreruleset/coreruleset/releases and
# set CRS_VERSION to the newest 4.x release. The default below is just a known
# 4.x release at the time of writing - it is NOT guaranteed to be the latest.
# =============================================================================
set -Eeuo pipefail

CRS_VERSION="${CRS_VERSION:-4.8.0}"
CRS_URL="https://github.com/coreruleset/coreruleset/archive/refs/tags/v${CRS_VERSION}.tar.gz"
MODSEC_DIR="/etc/nginx/modsec"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo." >&2
    exit 1
fi

echo "==> Installing the Nginx ModSecurity v3 module (Ubuntu package)"
apt-get update
apt-get install -y libnginx-mod-http-modsecurity curl ca-certificates
# The package adds a load_module line under /etc/nginx/modules-enabled/
# (normally 50-mod-http-modsecurity.conf - check with: ls /etc/nginx/modules-enabled/)
if ! grep -rqs "modsecurity" /etc/nginx/modules-enabled/; then
    echo "WARNING: no ModSecurity load_module line found in /etc/nginx/modules-enabled/." >&2
    echo "         Check the package installed correctly: dpkg -L libnginx-mod-http-modsecurity" >&2
fi

echo "==> Creating ${MODSEC_DIR} and /var/log/modsecurity"
install -d -o root -g root -m 755 "${MODSEC_DIR}"
# Nginx workers run as www-data and must be able to write the audit log.
install -d -o www-data -g adm -m 750 /var/log/modsecurity

echo "==> Downloading OWASP CRS v${CRS_VERSION} from the official GitHub repository"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT
curl -fsSL --proto '=https' --tlsv1.2 -o "${TMP}/crs.tar.gz" "${CRS_URL}"
echo "    SHA-256 of the download (record this in your report):"
sha256sum "${TMP}/crs.tar.gz" | sed 's/^/    /'
# Optional stronger check: the release page also publishes signed release
# tarballs (.asc). See the CRS documentation "Verifying releases".

CRS_DEST="${MODSEC_DIR}/coreruleset-${CRS_VERSION}"
if [[ -e "${CRS_DEST}" ]]; then
    echo "    ${CRS_DEST} already exists - keeping it (delete it to reinstall)."
else
    install -d -m 755 "${CRS_DEST}"
    tar -xzf "${TMP}/crs.tar.gz" -C "${CRS_DEST}" --strip-components=1 --no-same-owner
fi
ln -sfn "coreruleset-${CRS_VERSION}" "${MODSEC_DIR}/coreruleset"

echo "==> Preparing CRS setup files"
cd "${MODSEC_DIR}/coreruleset"
[[ -f crs-setup.conf ]] || cp crs-setup.conf.example crs-setup.conf
for f in rules/REQUEST-900-EXCLUSION-RULES-BEFORE-CRS rules/RESPONSE-999-EXCLUSION-RULES-AFTER-CRS; do
    if [[ -f "${f}.conf.example" && ! -f "${f}.conf" ]]; then
        cp "${f}.conf.example" "${f}.conf"
    fi
done
# main.conf includes plugins/*-config.conf, *-before.conf and *-after.conf.
# CRS 4 normally ships empty placeholders; create them if they are missing so
# the Include patterns always match a file.
install -d -m 755 plugins
for p in config before after; do
    ls plugins/*-"${p}".conf >/dev/null 2>&1 || : > "plugins/empty-${p}.conf"
done

echo "==> Installing UniVault ModSecurity config files"
install -o root -g root -m 644 "${SCRIPT_DIR}/modsecurity.conf"             "${MODSEC_DIR}/modsecurity.conf"
install -o root -g root -m 644 "${SCRIPT_DIR}/main.conf"                    "${MODSEC_DIR}/main.conf"
install -o root -g root -m 644 "${SCRIPT_DIR}/univault-crs-overrides.conf"  "${MODSEC_DIR}/univault-crs-overrides.conf"
install -o root -g root -m 644 "${SCRIPT_DIR}/logrotate-modsecurity"        /etc/logrotate.d/modsecurity
install -o root -g root -m 755 "${SCRIPT_DIR}/waf-mode.sh"                  /usr/local/sbin/waf-mode

echo
echo "Done. Installed CRS ${CRS_VERSION} in ${CRS_DEST}"
echo "Next: install /etc/nginx/sites-available/univault (see DEPLOY.md), then:"
echo "    sudo nginx -t && sudo systemctl reload nginx"
echo "    sudo waf-mode status"
