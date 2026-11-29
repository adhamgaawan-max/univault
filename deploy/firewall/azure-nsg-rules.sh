#!/usr/bin/env bash
# =============================================================================
# UniVault - Azure Network Security Group (NSG) rules, as Azure CLI commands
#
# Where to run: Azure Cloud Shell (Bash) in the Azure portal (the ">_" icon at
#   the top), or any machine with the Azure CLI logged in ("az login").
#   This is NOT run on the VM itself.
# Implements: SR-20 (cloud firewall: only 80/443 public, SSH only from admin IP,
#   everything else denied).
#
# PLACEHOLDERS - fill these in before running:
#   RESOURCE_GROUP  the resource group you created the VM in
#   NSG_NAME        the VM's NSG (the portal normally names it "<vm-name>-nsg";
#                   list them with: az network nsg list -o table)
#   ADMIN_IP        your own public IPv4 address (e.g. 203.0.113.25)
#
# Usage:  bash azure-nsg-rules.sh
# =============================================================================
set -euo pipefail

RESOURCE_GROUP="YOUR_RESOURCE_GROUP"   # PLACEHOLDER
NSG_NAME="YOUR_NSG_NAME"               # PLACEHOLDER
ADMIN_IP="ADMIN_IP"                    # PLACEHOLDER, e.g. 203.0.113.25

for v in RESOURCE_GROUP NSG_NAME ADMIN_IP; do
    case "${!v}" in YOUR_*|ADMIN_IP) echo "Please edit the placeholder ${v} first." >&2; exit 2 ;; esac
done

echo "Current rules (before changes):"
az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -o table

# The portal's "allow selected ports" option creates rules that are open to
# the WHOLE internet, usually named SSH, HTTP and HTTPS. Delete them; they are
# replaced by the stricter rules below. (Check the names in the table above;
# errors for names that do not exist are ignored.)
for name in SSH HTTP HTTPS default-allow-ssh; do
    az network nsg rule delete -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -n "$name" 2>/dev/null || true
done

# 100: SSH only from the administrator's IP
az network nsg rule create \
    --resource-group "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" \
    --name Allow-SSH-AdminIP-Only --priority 100 \
    --direction Inbound --access Allow --protocol Tcp \
    --source-address-prefixes "${ADMIN_IP}/32" --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges 22 \
    --description "SR-20: SSH only from admin IP"

# 110: HTTP from anywhere (only redirects to HTTPS + Let's Encrypt challenges)
az network nsg rule create \
    --resource-group "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" \
    --name Allow-HTTP-Internet --priority 110 \
    --direction Inbound --access Allow --protocol Tcp \
    --source-address-prefixes Internet --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges 80 \
    --description "SR-20: HTTP (redirect to HTTPS, ACME)"

# 120: HTTPS from anywhere
az network nsg rule create \
    --resource-group "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" \
    --name Allow-HTTPS-Internet --priority 120 \
    --direction Inbound --access Allow --protocol Tcp \
    --source-address-prefixes Internet --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges 443 \
    --description "SR-20: HTTPS"

# 4000: deny everything else inbound.
# Azure's built-in default rules (65000-65500) would allow traffic from the
# virtual network and the Azure load balancer; this explicit rule overrides
# them. That is fine for a single stand-alone VM.
az network nsg rule create \
    --resource-group "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" \
    --name Deny-All-Inbound --priority 4000 \
    --direction Inbound --access Deny --protocol '*' \
    --source-address-prefixes '*' --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges '*' \
    --description "SR-20: deny all other inbound traffic"

echo "Rules after changes:"
az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" -o table

# If your home IP changes later, update just the SSH rule:
#   az network nsg rule update -g "$RESOURCE_GROUP" --nsg-name "$NSG_NAME" \
#       -n Allow-SSH-AdminIP-Only --source-address-prefixes <NEW_IP>/32
