#!/usr/bin/env bash
# =============================================================================
# UniVault - switch the ModSecurity WAF between blocking, detection-only and off
#
# Goes on the server as:  /usr/local/sbin/waf-mode   (root:root, mode 755)
#   (installed by modsecurity/install-modsecurity-crs.sh)
# Implements: WAF requirement - controlled way to run the SQL injection tests
#             with the WAF in DetectionOnly/Off mode and then back in blocking mode.
#
# Usage:
#   sudo waf-mode on       # SecRuleEngine On            (BLOCKING - normal mode)
#   sudo waf-mode detect   # SecRuleEngine DetectionOnly (log only, never block)
#   sudo waf-mode off      # SecRuleEngine Off           (WAF completely disabled)
#   sudo waf-mode status   # show the current mode
#
# Always finish testing with:  sudo waf-mode on
# =============================================================================
set -euo pipefail

CONF="/etc/nginx/modsec/modsecurity.conf"

if [[ ! -f "${CONF}" ]]; then
    echo "Cannot find ${CONF} - has install-modsecurity-crs.sh been run?" >&2
    exit 1
fi

current() { grep -E '^[[:space:]]*SecRuleEngine[[:space:]]' "${CONF}" | awk '{print $2}'; }

case "${1:-status}" in
    on)     mode="On" ;;
    detect) mode="DetectionOnly" ;;
    off)    mode="Off" ;;
    status) echo "SecRuleEngine is currently: $(current)"; exit 0 ;;
    *)      echo "Usage: sudo waf-mode on|detect|off|status" >&2; exit 2 ;;
esac

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo." >&2
    exit 1
fi

cp -p "${CONF}" "${CONF}.bak"
sed -i -E "s/^([[:space:]]*SecRuleEngine)[[:space:]]+.*/\1 ${mode}/" "${CONF}"

if nginx -t -q; then
    systemctl reload nginx
    echo "WAF mode is now: $(current)"
    logger -t waf-mode "ModSecurity SecRuleEngine set to ${mode} by ${SUDO_USER:-root}"
    if [[ "${mode}" != "On" ]]; then
        echo "REMEMBER: run 'sudo waf-mode on' when you have finished testing."
    fi
else
    echo "nginx -t failed - restoring the previous config." >&2
    mv "${CONF}.bak" "${CONF}"
    exit 1
fi
