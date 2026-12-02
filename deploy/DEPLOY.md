# Deploying UniVault on Azure

This is how UniVault was deployed for the coursework: one Ubuntu 24.04 virtual machine on Azure, with Nginx,
ModSecurity, Gunicorn and PostgreSQL on the same server. Each step says which security requirement (SR) it
covers. Commands in `bash` blocks run on the server; the rest run on your own computer.

The examples use the real names from the deployment:

| Item | Value used |
|---|---|
| Region and size | Denmark East, Standard_B2als_v2 (2 vCPUs, 4 GiB) |
| DNS name | `univault-adham.denmarkeast.cloudapp.azure.com` |
| Admin user | `deploy` (SSH key only) |
| Resource group / NSG | `univault-rg` / `univault-vm-nsg` |

The config files still contain the placeholder `univault-example.uksouth.cloudapp.azure.com`. Step 6 replaces it
with the real DNS name.

## 1. Create the virtual machine

1. On your computer, create an SSH key and add it to the Windows key agent, so you only type the passphrase once:

   ```
   ssh-keygen -t ed25519 -C "univault-admin"
   ssh-add
   ```

   (The agent may first need `Set-Service ssh-agent -StartupType Manual; Start-Service ssh-agent` in an admin PowerShell.)
2. In the Azure portal, create a virtual machine:
   * Image Ubuntu Server 24.04 LTS (x64), security type Trusted launch, no Spot discount.
   * Size Standard_B2als_v2. Azure for Students only allows some regions and sizes, so check under *See all sizes*.
   * Authentication SSH public key, username `deploy`, paste the contents of `id_ed25519.pub`.
   * Inbound ports SSH, HTTP and HTTPS (SSH is restricted in step 3). Standard SSD disk.
3. On the VM's Overview page, set a static IP and a DNS name label (`univault-adham`).

## 2. First login and updates (SR-18)

```
ssh deploy@univault-adham.denmarkeast.cloudapp.azure.com
```

```bash
sudo apt update && sudo apt full-upgrade -y
sudo reboot        # only if /var/run/reboot-required exists
```

## 3. Restrict SSH in the Azure firewall (SR-20)

In the portal: Network security groups, `univault-vm-nsg`, Inbound security rules, rule **SSH**. Set the source to
**IP Addresses** and enter your current public IP. HTTP and HTTPS stay open to everyone.
`firewall/azure-nsg-rules.sh` does the same with the Azure CLI.

A home IP address changes from time to time. When SSH stops connecting, update this rule with the new IP.

## 4. Install the packages

```bash
sudo apt install -y nginx libnginx-mod-http-modsecurity postgresql postgresql-contrib \
    python3-venv python3-dev build-essential libpq-dev certbot python3-certbot-nginx \
    fail2ban python3-systemd ufw unattended-upgrades lynis curl
sudo lynis audit system --quiet > ~/lynis-before.txt    # baseline score for the report
```

## 5. App user and folders

The app runs as its own user, which can't log in, can't use sudo and can't change the code.

```bash
sudo adduser --system --group --home /srv/univault --no-create-home --shell /usr/sbin/nologin univault
sudo install -d -o root     -g root     -m 755  /srv/univault
sudo install -d -o deploy   -g deploy   -m 755  /srv/univault/app /srv/univault/venv
sudo install -d -o univault -g univault -m 755  /srv/univault/static
sudo install -d -o univault -g www-data -m 2750 /srv/univault/protected_media    # uploads, outside the web root
```

## 6. Copy the code

On your computer, from the project folder:

```
git archive -o univault.tar HEAD
scp univault.tar deploy@univault-adham.denmarkeast.cloudapp.azure.com:/tmp/
```

On the server:

```bash
tar -xf /tmp/univault.tar -C /srv/univault/app && rm /tmp/univault.tar
D=/srv/univault/app/deploy
sed -i 's/univault-example\.uksouth\.cloudapp\.azure\.com/univault-adham.denmarkeast.cloudapp.azure.com/g' \
    $D/univault.env.example $D/nginx/univault.conf $D/nginx/univault-bootstrap-http.conf
```

## 7. PostgreSQL (SR-15)

The database only listens on the server itself and uses SCRAM-SHA-256 passwords. The app's role can read and
write data but can't change the tables or edit the audit log.

```bash
sudo install -o postgres -g postgres -m 644 $D/postgresql/univault-postgresql.conf /etc/postgresql/16/main/conf.d/univault.conf
sudo cp /etc/postgresql/16/main/pg_hba.conf /etc/postgresql/16/main/pg_hba.conf.orig
sudo install -o postgres -g postgres -m 640 $D/postgresql/pg_hba.conf /etc/postgresql/16/main/pg_hba.conf
sudo systemctl restart postgresql
sudo -u postgres psql -f $D/postgresql/01-create-db-and-roles.sql     # asks for the two role passwords
sudo ss -tlnp | grep 5432                                              # must show 127.0.0.1 only
```

Generate the two passwords with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Keep the
univault_migrate password in a root-only file (`/root/univault-migrate-password`, mode 600) for migrations.

## 8. Python environment

```bash
python3 -m venv /srv/univault/venv
/srv/univault/venv/bin/pip install --upgrade pip
/srv/univault/venv/bin/pip install -r /srv/univault/app/requirements.txt
```

## 9. Secrets file (SR-17)

```bash
sudo install -d -o root -g univault -m 750 /etc/univault
sudo install -o root -g univault -m 640 $D/univault.env.example /etc/univault/univault.env
sudo nano /etc/univault/univault.env       # replace every CHANGE_ME value
sudo install -o root -g root -m 755 $D/scripts/univault-manage.sh /usr/local/sbin/univault-manage
```

How to generate each value is written at the top of the file. `DB_PASSWORD` is the univault_app password from
step 7. Keep copies of `FIELD_ENCRYPTION_KEY` and `AUDIT_HMAC_KEY` off the server.

## 10. Tables, audit log lock-down and first accounts (SR-15, SR-16)

```bash
sudo sh -c "univault-manage --migrate-role migrate < /root/univault-migrate-password"
sudo -u postgres psql -f $D/postgresql/02-post-migrate-grants.sql     # run again after every migrate
sudo univault-manage collectstatic --noinput
sudo univault-manage check --deploy
sudo univault-manage setup_roles
sudo univault-manage bootstrap_admin --username admin1 --email admin1@simpsons.example --university-id S0001 --role "System Administrator"
sudo univault-manage bootstrap_admin --username security1 --email security1@simpsons.example --university-id S0002 --role "Security & Compliance Officer"
```

The grants script must end with two `permission denied for table audit_auditevent` errors. They prove the app
can't change or delete audit records. Each `bootstrap_admin` prints a temporary password once; the user changes
it and sets up 2FA at first login. All other accounts are then created through UniVault itself.

## 11. Gunicorn

```bash
sudo install -o root -g root -m 644 $D/systemd/univault-gunicorn.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now univault-gunicorn
systemd-analyze security univault-gunicorn       # sandbox score (3.0 "OK" on this server)
```

## 12. Nginx, HTTPS and the WAF (SR-12, SR-20, SR-21)

```bash
sudo sed -i -E 's/^(\s*)ssl_protocols .*/\1ssl_protocols TLSv1.2 TLSv1.3;/' /etc/nginx/nginx.conf
sudo install -o root -g root -m 644 $D/nginx/univault-limits.conf /etc/nginx/conf.d/
sudo install -o root -g root -m 644 $D/nginx/snippets/univault-security-headers.conf $D/nginx/snippets/univault-proxy.conf /etc/nginx/snippets/

# temporary HTTP site to get the first certificate
sudo rm -f /etc/nginx/sites-enabled/default && sudo install -d -m 755 /var/www/certbot
sudo install -o root -g root -m 644 $D/nginx/univault-bootstrap-http.conf /etc/nginx/sites-available/univault-bootstrap
sudo ln -s /etc/nginx/sites-available/univault-bootstrap /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
M=univault-adham.denmarkeast.cloudapp.azure.com
sudo certbot certonly --webroot -w /var/www/certbot -d $M --register-unsafely-without-email --agree-tos --dry-run
sudo certbot certonly --webroot -w /var/www/certbot -d $M --register-unsafely-without-email --agree-tos
sudo install -o root -g root -m 755 $D/nginx/reload-nginx.sh /etc/letsencrypt/renewal-hooks/deploy/

# WAF, then the real site
sudo CRS_VERSION=4.8.0 bash $D/modsecurity/install-modsecurity-crs.sh     # note the SHA-256 it prints
sudo rm /etc/nginx/sites-enabled/univault-bootstrap /etc/nginx/sites-available/univault-bootstrap
sudo install -o root -g root -m 644 $D/nginx/univault.conf /etc/nginx/sites-available/univault
sudo ln -s /etc/nginx/sites-available/univault /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl restart nginx
sudo waf-mode status        # SecRuleEngine is currently: On
```

`--agree-tos` accepts the Let's Encrypt Subscriber Agreement. CRS 4.8.0 is used because Ubuntu's ModSecurity
engine (3.0.12) can't load the newer 4.2x rule files, and Nginx refuses to start with them.

## 13. Host firewall, Fail2ban and SSH (SR-19, SR-20)

```bash
sudo bash $D/firewall/ufw-setup.sh
sudo install -o root -g root -m 644 $D/fail2ban/jail.local /etc/fail2ban/jail.local
sudo systemctl enable fail2ban && sudo systemctl restart fail2ban
sudo install -o root -g root -m 644 $D/ssh/99-univault-hardening.conf /etc/ssh/sshd_config.d/
sudo grep -i passwordauthentication /etc/ssh/sshd_config.d/*.conf     # earlier files must not say "yes"
sudo sshd -t && sudo systemctl restart ssh
```

Keep the current SSH session open and check that a new login works before closing it. If you get locked out, use
the VM's *Run command* or *Serial console* in the portal.

## 14. Backups and a restore test (SR-23)

```bash
sudo install -d -o postgres -g postgres -m 700 /var/backups/univault
sudo install -d -o univault -g univault -m 700 /var/backups/univault-media
sudo install -o root -g root -m 755 $D/backup/univault-backup.sh $D/backup/univault-media-backup.sh /usr/local/sbin/
sudo install -o root -g root -m 644 $D/systemd/univault-backup.* $D/systemd/univault-media-backup.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now univault-backup.timer univault-media-backup.timer
sudo systemctl start univault-backup.service univault-media-backup.service

# restore the newest dump into a scratch database and compare with the live one
L=$(sudo sh -c "ls -1t /var/backups/univault/*.dump | head -1")
sudo -u postgres createdb univault_restore_test
sudo -u postgres pg_restore --no-owner --no-privileges -d univault_restore_test "$L"
sudo -u postgres psql -Atd univault_restore_test -c "SELECT count(*) FROM audit_auditevent;"
sudo -u postgres psql -Atd univault -c "SELECT count(*) FROM audit_auditevent;"
sudo -u postgres dropdb univault_restore_test
```

Once a week, copy the newest database and media backups off the server with `scp` and keep them on an encrypted drive.

## 15. Automatic security updates (SR-18)

```bash
sudo install -o root -g root -m 644 $D/unattended-upgrades/20auto-upgrades $D/unattended-upgrades/52univault-unattended-upgrades /etc/apt/apt.conf.d/
sudo unattended-upgrade --dry-run
```

## 16. Lynis audit

```bash
sudo lynis audit system --quiet > ~/lynis-after.txt
sudo grep -i "hardening index" /var/log/lynis.log | tail -1      # 64 before, 71 after on this server
```

## 17. Updating the app later

Copy the new code as in step 6, then:

```bash
/srv/univault/venv/bin/pip install -r /srv/univault/app/requirements.txt
sudo sh -c "univault-manage --migrate-role migrate < /root/univault-migrate-password"
sudo -u postgres psql -f $D/postgresql/02-post-migrate-grants.sql
sudo univault-manage collectstatic --noinput
sudo systemctl restart univault-gunicorn
```

## 18. Saving credit

Auto-shutdown isn't available in every region, so stop the VM in the portal after each session. It must show
**Stopped (deallocated)**; shutting down from inside Ubuntu still costs money. The disk and static IP cost a
little even when the VM is stopped. Delete the resource group once the coursework is marked.

## Useful commands

```bash
sudo systemctl status nginx univault-gunicorn postgresql fail2ban --no-pager
journalctl -u univault-gunicorn -f
sudo tail -f /var/log/nginx/univault.error.log
sudo ufw status verbose
sudo fail2ban-client status nginx-limit-req
sudo waf-mode status            # on | detect | off for the WAF tests, always finish with: sudo waf-mode on
sudo univault-manage verify_audit
```
