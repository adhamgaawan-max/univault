# UniVault – Deployment and Hardening Guide

This guide takes you from nothing to a running, hardened UniVault server on an
Azure for Students virtual machine (VM). It assumes you are new to Linux and
Django, so every command is written out in full. Do the steps **in order**.

Each step starts with a **Why** line: what the step protects against and which
security requirement (SR-xx) from the coursework report it covers.

> **Target:** Azure VM, size **B2s**, region **UK South**, **Ubuntu Server 24.04 LTS**,
> Nginx 1.24, PostgreSQL 16, ModSecurity v3, Django 5.2, Gunicorn.

---

## 0. Before you start

### Placeholders you must replace

| Placeholder | What to put instead | Where it appears |
|---|---|---|
| `univault-example.uksouth.cloudapp.azure.com` | Your real Azure DNS name (step 2) | `nginx/*.conf`, `univault.env.example`, commands below |
| `ADMIN_IP` | Your own public IPv4 address (e.g. `203.0.113.25`) | `firewall/*.sh`, `fail2ban/jail.local`, commands below |
| `YOUR_RESOURCE_GROUP`, `YOUR_NSG_NAME` | Your Azure resource group and NSG name | `firewall/azure-nsg-rules.sh` |
| `CHANGE_ME_...` | Strong random secrets you generate on the server | `/etc/univault/univault.env` |
| `you@example.com` | Your e-mail (for Let's Encrypt expiry notices) | step 11 |
| `YOUR_GITHUB_USER/univault` | Your GitHub repository | step 6 |

To find your public IP, run this **on your own computer** (Windows PowerShell has `curl.exe`):

```
curl.exe https://ifconfig.me
```

### How to read the commands

* Lines in grey boxes are typed into the **server's** terminal (after you have
  logged in with SSH) unless the step says "on your own computer" or "in Azure Cloud Shell".
* `sudo` runs a command as the administrator. It is needed for system changes.
* `nano FILE` opens a simple text editor. Save with **Ctrl+O, Enter**, exit with **Ctrl+X**.
* To save typing, many steps use this shortcut for the folder that holds these deploy files on the server:

  ```bash
  D=/srv/univault/app/deploy
  ```

  If you open a new SSH session, type that line again.

### Map of the files in this folder

| File in `deploy/` | Goes to (on the server) | Requirement |
|---|---|---|
| `univault.env.example` | `/etc/univault/univault.env` (filled in) | secrets, SR-15 |
| `nginx/univault-limits.conf` | `/etc/nginx/conf.d/univault-limits.conf` | SR-21, SR-03 |
| `nginx/snippets/univault-security-headers.conf` | `/etc/nginx/snippets/` | SR-12, headers |
| `nginx/snippets/univault-proxy.conf` | `/etc/nginx/snippets/` | SR-12 |
| `nginx/univault-bootstrap-http.conf` | `/etc/nginx/sites-available/univault-bootstrap` (temporary) | SR-12 |
| `nginx/univault.conf` | `/etc/nginx/sites-available/univault` | SR-12, SR-21, SR-03, WAF |
| `nginx/reload-nginx.sh` | `/etc/letsencrypt/renewal-hooks/deploy/` | SR-12 |
| `modsecurity/*` | `/etc/nginx/modsec/` (via `install-modsecurity-crs.sh`) | WAF |
| `firewall/ufw-setup.sh` | run once on the server | SR-20 |
| `firewall/azure-nsg-rules.sh` | run in Azure Cloud Shell | SR-20 |
| `ssh/99-univault-hardening.conf` | `/etc/ssh/sshd_config.d/` | SR-19 |
| `fail2ban/jail.local` | `/etc/fail2ban/jail.local` | SR-19, SR-21 |
| `postgresql/univault-postgresql.conf` | `/etc/postgresql/16/main/conf.d/univault.conf` | SR-15 |
| `postgresql/pg_hba.conf` | `/etc/postgresql/16/main/pg_hba.conf` | SR-15 |
| `postgresql/01-create-db-and-roles.sql` | run once with `psql` | SR-15 |
| `postgresql/02-post-migrate-grants.sql` | run with `psql` after every migration | SR-15, audit log |
| `systemd/univault-gunicorn.service` | `/etc/systemd/system/` | process isolation |
| `systemd/univault-backup.service` + `.timer` | `/etc/systemd/system/` | SR-23 |
| `backup/univault-backup.sh` | `/usr/local/sbin/univault-backup.sh` | SR-23 |
| `scripts/univault-manage.sh` | `/usr/local/sbin/univault-manage` | SR-15 |
| `unattended-upgrades/*` | `/etc/apt/apt.conf.d/` | SR-18 |

---

## 1. Create the virtual machine in the Azure portal

**Why:** a fresh, minimal, supported operating system that you log in to with a key instead of a password is the base for everything else (SR-19, SR-20).

1. **On your own computer**, create an Ed25519 SSH key if you do not have one
   (Windows 10/11 PowerShell has OpenSSH built in):

   ```
   ssh-keygen -t ed25519 -C "univault-admin"
   ```

   Press Enter to accept the default file (`C:\Users\<you>\.ssh\id_ed25519`) and
   **choose a passphrase**. The file ending in `.pub` is your *public* key; the
   other file is your *private* key – never share it or copy it anywhere else.
2. Go to <https://portal.azure.com> and sign in with your university account.
3. Search for **Virtual machines** → **Create** → **Azure virtual machine**.
4. **Basics** tab:
   * Subscription: **Azure for Students**.
   * Resource group: **Create new** → e.g. `univault-rg` (write this down – it is `YOUR_RESOURCE_GROUP`).
   * Virtual machine name: e.g. `univault-vm`.
   * Region: **(Europe) UK South**.
   * Availability options: *No infrastructure redundancy required*.
   * Security type: *Trusted launch virtual machines* (default).
   * Image: **Ubuntu Server 24.04 LTS – x64 Gen2**.
   * Size: **Standard_B2s** (2 vCPU, 4 GiB RAM). Click *See all sizes* if it is not shown.
   * Authentication type: **SSH public key**.
   * Username: **`deploy`**.
   * SSH public key source: **Use existing public key**, then paste the whole
     content of `id_ed25519.pub` (open it in Notepad). Azure can also generate a
     key for you – if you use that option, choose the **Ed25519** format and
     keep the downloaded `.pem` file safe.
   * Public inbound ports: **Allow selected ports** → tick **SSH (22)**, **HTTP (80)**, **HTTPS (443)**.
     (Azure will warn that SSH is open to the internet – we lock it down in step 3.)
5. **Disks** tab: OS disk type *Standard SSD* is enough and cheaper. Leave encryption at the default.
6. **Networking** tab: leave the defaults (a new virtual network, a new public IP,
   *NIC network security group: Basic*). Note the NSG name shown later – usually
   `univault-vm-nsg` (this is `YOUR_NSG_NAME`).
7. **Management** tab: you may enable **Auto-shutdown** (e.g. 23:00 UK time) – it
   *deallocates* the VM every evening, which saves credit (see step 21).
8. **Review + create** → **Create**. Wait until the deployment says *Complete*.

## 2. Set the DNS name label

**Why:** Let's Encrypt only issues certificates for a domain name, not a bare IP address, and HTTPS is required (SR-12).

1. Open the VM → **Overview** → next to **DNS name** click **Not configured**
   (or open the **Public IP address** resource → **Configuration**).
2. Set **Assignment** to **Static** if it is not already (so the IP survives stopping the VM).
3. Type a DNS name label, e.g. `univault-yourname` → **Save**. Your name will be
   `univault-yourname.uksouth.cloudapp.azure.com`.
   This replaces the placeholder `univault-example.uksouth.cloudapp.azure.com` everywhere.

## 3. Lock down the Azure Network Security Group (NSG)

**Why:** the cloud firewall drops unwanted traffic before it even reaches the VM; only 80/443 are public and SSH is allowed only from your IP (SR-20).

1. In the portal, click the **Cloud Shell** icon (`>_`, top bar) and choose **Bash**.
2. Upload `deploy/firewall/azure-nsg-rules.sh` (Cloud Shell toolbar → *Manage files* → *Upload*),
   or open `nano azure-nsg-rules.sh` and paste it in.
3. Edit the three placeholders at the top (`RESOURCE_GROUP`, `NSG_NAME`, `ADMIN_IP`), then run:

   ```bash
   bash azure-nsg-rules.sh
   ```

4. Check the table printed at the end: rules 100 (SSH from your IP only),
   110 (HTTP), 120 (HTTPS) and 4000 (Deny all). The old open "SSH" rule must be gone.

> If your home IP changes (common with home broadband), you will not be able to
> SSH in. Update rule `Allow-SSH-AdminIP-Only` in the portal (NSG → *Inbound security rules*),
> and the UFW rule from step 13 using the **Serial console** (VM → *Help* → *Serial console*).

## 4. First login and system update

**Why:** a new image is already weeks old; installing all current patches closes known vulnerabilities before the server goes live (SR-18).

**On your own computer:**

```
ssh deploy@univault-example.uksouth.cloudapp.azure.com
```

(Type `yes` the first time to accept the server's fingerprint.) Then, on the server:

```bash
sudo apt update
sudo apt full-upgrade -y
sudo reboot
```

Wait one minute and log in again with the same `ssh` command.

## 5. Install the software packages

**Why:** we install only what UniVault needs, all from Ubuntu's signed repositories, so every package receives security updates (SR-18, and supports SR-12/15/19/20/21).

```bash
sudo apt install -y nginx libnginx-mod-http-modsecurity \
    postgresql postgresql-contrib \
    python3-venv python3-dev build-essential libpq-dev git \
    certbot python3-certbot-nginx \
    fail2ban python3-systemd ufw unattended-upgrades lynis curl
```

* `python3-dev build-essential libpq-dev` are only needed if a Python package in
  `requirements.txt` must be compiled (e.g. `psycopg` without the `[binary]` extra).
* `python3-systemd` lets Fail2ban read the SSH log from the systemd journal.

Optional but useful for your report – a **baseline** Lynis scan before hardening:

```bash
sudo lynis audit system --quiet > ~/lynis-before.txt 2>&1
grep -i "hardening index" /var/log/lynis.log | tail -1
```

## 6. Create the app user, folders, and get the code

**Why:** the website runs as its own unprivileged user that cannot log in, cannot use sudo and cannot change its own code, so a bug in the app cannot take over the server (least privilege).

```bash
# System user for the app: no login shell, no home directory contents.
sudo adduser --system --group --home /srv/univault --no-create-home \
     --shell /usr/sbin/nologin univault

# Folder layout
sudo install -d -o root     -g root     -m 755  /srv/univault
sudo install -d -o deploy   -g deploy   -m 755  /srv/univault/app
sudo install -d -o deploy   -g deploy   -m 755  /srv/univault/venv
sudo install -d -o univault -g univault -m 755  /srv/univault/static
# Uploaded files: OUTSIDE the web root. Group www-data so Nginx can read them
# for X-Accel-Redirect; setgid bit (2) so new files/folders keep that group.
sudo install -d -o univault -g www-data -m 2750 /srv/univault/protected_media
```

The code belongs to `deploy` (your admin user), so the running app (`univault`) can
read it but never change it.

**Get the code from GitHub.** If the repository is **private**, first create a
read-only *deploy key* on the server and add it on GitHub (repository →
*Settings* → *Deploy keys* → *Add deploy key*, leave *Allow write access* **unticked**):

```bash
ssh-keygen -t ed25519 -C "univault-server-deploy-key" -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub        # copy this into GitHub
cat >> ~/.ssh/config <<'EOF'
Host github.com
    IdentityFile ~/.ssh/github_deploy
    IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
```

Then clone (use the HTTPS URL instead if the repository is public):

```bash
git clone git@github.com:YOUR_GITHUB_USER/univault.git /srv/univault/app
ls /srv/univault/app          # you should see manage.py, requirements.txt and deploy/
D=/srv/univault/app/deploy
```

> This guide assumes the repository root is the Django project folder (the one with
> `manage.py`). If `manage.py` is in a sub-folder, adjust `/srv/univault/app` paths.

## 7. Set up PostgreSQL

**Why:** the database only listens on the machine itself, uses SCRAM-SHA-256 passwords, and the website's role cannot change the database structure or alter the audit log (SR-15).

```bash
# Server settings: localhost only, scram-sha-256
sudo install -o postgres -g postgres -m 644 $D/postgresql/univault-postgresql.conf \
     /etc/postgresql/16/main/conf.d/univault.conf

# Client authentication rules (keep a backup of Ubuntu's original)
sudo cp /etc/postgresql/16/main/pg_hba.conf /etc/postgresql/16/main/pg_hba.conf.orig
sudo install -o postgres -g postgres -m 640 $D/postgresql/pg_hba.conf \
     /etc/postgresql/16/main/pg_hba.conf

sudo systemctl restart postgresql
sudo -u postgres psql -c "SHOW listen_addresses;" -c "SHOW password_encryption;"
```

Expected: `localhost` and `scram-sha-256`.

Generate two strong passwords and keep them in your password manager:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'   # for univault_migrate
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'   # for univault_app
```

Create the database and roles (you will be asked to type each password twice):

```bash
sudo -u postgres psql -f $D/postgresql/01-create-db-and-roles.sql
```

Check that nothing listens on the network:

```bash
sudo ss -tlnp | grep 5432     # must show only 127.0.0.1:5432 and [::1]:5432
```

## 8. Python virtual environment and dependencies

**Why:** an isolated environment keeps the app's libraries separate from the system's and makes the installed versions reproducible from `requirements.txt`.

```bash
python3 -m venv /srv/univault/venv
/srv/univault/venv/bin/pip install --upgrade pip
/srv/univault/venv/bin/pip install -r /srv/univault/app/requirements.txt
/srv/univault/venv/bin/pip show gunicorn || /srv/univault/venv/bin/pip install gunicorn
```

(These run as `deploy`, who owns `/srv/univault/venv` – no `sudo` needed.)
If `gunicorn` was missing, ask the Django developer to add it to `requirements.txt`.

## 9. Put the secrets file in place

**Why:** secrets live in one root-owned file outside the code, so they never end up in Git and other users on the server cannot read them (SR-15).

```bash
sudo install -d -o root -g univault -m 750 /etc/univault
sudo install -o root -g univault -m 640 $D/univault.env.example /etc/univault/univault.env
```

Generate values:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(64))'     # DJANGO_SECRET_KEY
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'     # AUDIT_HMAC_KEY
# FIELD_ENCRYPTION_KEY is a Fernet key (UniVault uses the cryptography library's Fernet):
/srv/univault/venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Edit the file and replace every `CHANGE_ME_...` value, and the DNS name:

```bash
sudo nano /etc/univault/univault.env
sudo ls -l /etc/univault/univault.env     # must show: -rw-r----- root univault
```

* `DB_PASSWORD` = the **univault_app** password from step 7.
* Keep `DJANGO_DEBUG='False'`.
* Save a copy of `FIELD_ENCRYPTION_KEY` and `AUDIT_HMAC_KEY` in your password manager – without
  them, restored backups cannot be decrypted and the audit log cannot be verified.
* Never put a comment at the end of a value line (systemd would read it as part of the value).

Install the helper that runs `manage.py` commands as the right user:

```bash
sudo install -o root -g root -m 755 $D/scripts/univault-manage.sh /usr/local/sbin/univault-manage
```

## 10. Migrations, static files, audit-log lock-down, admin user

**Why:** the database tables are created by the schema-owner role only; afterwards the website's role is restricted so the audit log is append-only (SR-15, audit integrity).

```bash
# 1) Create the tables as univault_migrate (asks for its password)
sudo univault-manage --migrate-role migrate

# 2) Lock down the audit log (run this after EVERY migrate)
sudo -u postgres psql -f $D/postgresql/02-post-migrate-grants.sql
```

At the end of the second command you must see **two** lines like
`ERROR: permission denied for table audit_auditevent` – that is the proof that the
web app cannot change or delete audit records. Save this output for your report.

```bash
# 3) Collect static files into /srv/univault/static
sudo univault-manage collectstatic --noinput

# 4) Django's own production security check (fix any warnings it shows)
sudo univault-manage check --deploy

# 5) Create the roles, then the first staff accounts (UniVault does not use Django's admin site).
#    Privileged roles normally need a second person's approval; accounts made here start approved.
sudo univault-manage setup_roles
sudo univault-manage bootstrap_admin --username admin1 --email admin1@simpsons.example      --university-id S0001 --role "System Administrator"
sudo univault-manage bootstrap_admin --username security1 --email security1@simpsons.example      --university-id S0002 --role "Security & Compliance Officer"
```

Each command prints a temporary password once. Give it to that person; they must change it and
set up 2FA at first login. Never run `seed_demo` on the server (it refuses to run when DEBUG is off).

## 11. Start Gunicorn

**Why:** the app server runs as `univault` inside a systemd sandbox – read-only file system, private `/tmp`, no new privileges – and is restarted automatically if it crashes.

```bash
sudo install -o root -g root -m 644 $D/systemd/univault-gunicorn.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now univault-gunicorn
systemctl status univault-gunicorn --no-pager
ls -l /run/univault/          # gunicorn.sock owned by univault:www-data
```

Quick test that Nginx's user can reach Django through the socket:

```bash
sudo -u www-data curl -s -o /dev/null -w "%{http_code}\n" \
  --unix-socket /run/univault/gunicorn.sock \
  -H "Host: univault-example.uksouth.cloudapp.azure.com" \
  -H "X-Forwarded-Proto: https" http://localhost/accounts/login/
```

`200` means it works. If not: `journalctl -u univault-gunicorn -n 50`.

For your report, the sandbox score:

```bash
systemd-analyze security univault-gunicorn
```

## 12. Nginx, the Let's Encrypt certificate, and the WAF

**Why:** all traffic is encrypted with TLS 1.2/1.3 only, HTTP is redirected to HTTPS, HSTS is sent, security headers are added, login brute force is rate-limited, and the WAF blocks common attacks such as SQL injection (SR-12, SR-21, SR-03, WAF).

### 12a. TLS versions and shared settings

```bash
# Allow only TLS 1.2 and 1.3 in Ubuntu's main nginx.conf
sudo sed -i -E 's/^(\s*)ssl_protocols .*/\1ssl_protocols TLSv1.2 TLSv1.3;/' /etc/nginx/nginx.conf
grep -n ssl_protocols /etc/nginx/nginx.conf

sudo install -o root -g root -m 644 $D/nginx/univault-limits.conf /etc/nginx/conf.d/
sudo install -o root -g root -m 644 $D/nginx/snippets/univault-security-headers.conf /etc/nginx/snippets/
sudo install -o root -g root -m 644 $D/nginx/snippets/univault-proxy.conf /etc/nginx/snippets/
```

### 12b. Temporary HTTP site, then the certificate

```bash
MYDOMAIN=univault-example.uksouth.cloudapp.azure.com     # <-- your real DNS name

sudo rm -f /etc/nginx/sites-enabled/default
sudo install -d -m 755 /var/www/certbot
sudo install -o root -g root -m 644 $D/nginx/univault-bootstrap-http.conf /etc/nginx/sites-available/univault-bootstrap
sudo sed -i "s/univault-example.uksouth.cloudapp.azure.com/$MYDOMAIN/g" /etc/nginx/sites-available/univault-bootstrap
sudo ln -s /etc/nginx/sites-available/univault-bootstrap /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

First do a **dry run** against Let's Encrypt's test system (avoids hitting rate limits if something is wrong):

```bash
sudo certbot certonly --webroot -w /var/www/certbot -d "$MYDOMAIN" \
     --email you@example.com --agree-tos --no-eff-email --dry-run
```

If that says *The dry run was successful*, get the real certificate:

```bash
sudo certbot certonly --webroot -w /var/www/certbot -d "$MYDOMAIN" \
     --email you@example.com --agree-tos --no-eff-email
sudo ls /etc/letsencrypt/live/$MYDOMAIN/     # fullchain.pem, privkey.pem ...

# Reload Nginx automatically after every renewal
sudo install -o root -g root -m 755 $D/nginx/reload-nginx.sh /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
systemctl list-timers certbot.timer           # renewals run automatically twice a day
```

(`--agree-tos` means you accept the Let's Encrypt Subscriber Agreement – read it first.)

### 12c. Install ModSecurity and the OWASP Core Rule Set 4

Check the newest 4.x version at <https://github.com/coreruleset/coreruleset/releases>
and put it in `CRS_VERSION`:

```bash
sudo CRS_VERSION=4.8.0 bash $D/modsecurity/install-modsecurity-crs.sh
```

Write the printed SHA-256 value into your report.

### 12d. Switch to the real site

```bash
sudo rm /etc/nginx/sites-enabled/univault-bootstrap
sudo rm /etc/nginx/sites-available/univault-bootstrap
sudo install -o root -g root -m 644 $D/nginx/univault.conf /etc/nginx/sites-available/univault
sudo sed -i "s/univault-example.uksouth.cloudapp.azure.com/$MYDOMAIN/g" /etc/nginx/sites-available/univault
sudo ln -s /etc/nginx/sites-available/univault /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo waf-mode status        # should say: On
```

Test a renewal works with the final config: `sudo certbot renew --dry-run`.

Open `https://<your DNS name>/accounts/login/` in your browser – you should see the
padlock and the UniVault login page.

## 13. Host firewall (UFW)

**Why:** a second firewall on the VM itself, so that even if the Azure NSG is changed by mistake only ports 80/443 and SSH-from-your-IP are reachable (SR-20).

```bash
sudo bash $D/firewall/ufw-setup.sh ADMIN_IP      # e.g. 203.0.113.25
```

Keep your current SSH session open and check in a **second** terminal on your
computer that `ssh deploy@<your DNS name>` still works.

## 14. Fail2ban

**Why:** IP addresses that repeatedly fail SSH logins or keep hitting the rate limits are banned at firewall level for an hour, or longer if they come back (SR-19, SR-21, SR-03).

```bash
sudo install -o root -g root -m 644 $D/fail2ban/jail.local /etc/fail2ban/jail.local
sudo sed -i "s/ADMIN_IP/203.0.113.25/" /etc/fail2ban/jail.local   # <-- your real IP
sudo systemctl enable fail2ban
sudo systemctl restart fail2ban
sudo fail2ban-client status
sudo fail2ban-client status sshd
sudo fail2ban-client status nginx-limit-req
```

If Fail2ban does not start: `journalctl -u fail2ban -n 50`.
To unban someone: `sudo fail2ban-client set sshd unbanip 198.51.100.7`.

## 15. Harden SSH

**Why:** only the `deploy` user may log in, only with a key, never as root, with few attempts – this defeats password guessing and stolen-password attacks (SR-19).

```bash
sudo install -o root -g root -m 644 $D/ssh/99-univault-hardening.conf /etc/ssh/sshd_config.d/
```

**Important:** for SSH, the *first* value it reads wins, and Ubuntu/Azure may
already have files such as `50-cloud-init.conf` that are read *before* ours. Look:

```bash
ls /etc/ssh/sshd_config.d/
sudo grep -H -i passwordauthentication /etc/ssh/sshd_config.d/*.conf /etc/ssh/sshd_config
```

If any earlier file says `PasswordAuthentication yes`, change it to `no` with `sudo nano`.
Then check and apply:

```bash
sudo sshd -t                     # no output = syntax OK
sudo systemctl restart ssh
sudo sshd -T | grep -Ei 'permitrootlogin|passwordauthentication|kbdinteractive|pubkeyauthentication|allowusers|maxauthtries|logingracetime|x11forwarding'
```

> **Warning: do NOT close your current SSH window yet.** Open a **second** terminal on your
> computer and run `ssh deploy@<your DNS name>`. Only when that new login works
> may you close the first one. If it fails, fix the problem from the first
> window (or delete the drop-in file and restart ssh). If you are fully locked
> out, use the Azure **Serial console** or *Help → Reset password* in the portal.

Your key should be Ed25519. Check on the server:
`ssh-keygen -lf ~/.ssh/authorized_keys` (the line should end in `(ED25519)`).

## 16. Daily backups

**Why:** a daily, private copy of the database (kept 14 days), plus a weekly copy off the server and a tested restore, means data can be recovered after a mistake, an attack or a lost VM (SR-23).

```bash
sudo install -d -o postgres -g postgres -m 700 /var/backups/univault
sudo install -o root -g root -m 755 $D/backup/univault-backup.sh /usr/local/sbin/univault-backup.sh
sudo install -o root -g root -m 644 $D/systemd/univault-backup.service $D/systemd/univault-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now univault-backup.timer

# Run one backup now and check it
sudo systemctl start univault-backup.service
journalctl -u univault-backup.service -n 20 --no-pager
sudo ls -l /var/backups/univault/          # files must be -rw------- postgres postgres
systemctl list-timers univault-backup.timer
```

The timer runs every night at about 02:30. Because the VM is often switched off,
`Persistent=true` makes a missed backup run soon after the next start.

The database dump does **not** contain uploaded files (materials and submissions), so they get
their own daily backup, run as the `univault` user that owns them:

```bash
sudo install -d -o univault -g univault -m 700 /var/backups/univault-media
sudo install -o root -g root -m 755 $D/backup/univault-media-backup.sh /usr/local/sbin/univault-media-backup.sh
sudo install -o root -g root -m 644 $D/systemd/univault-media-backup.service $D/systemd/univault-media-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now univault-media-backup.timer
sudo systemctl start univault-media-backup.service
journalctl -u univault-media-backup.service -n 20 --no-pager
```

Include the newest file from `/var/backups/univault-media/` in the weekly copy below as well.

### 16a. Weekly manual copy off the server

Do this once a week, from the admin IP:

1. **On the server**, copy the newest backup to your home folder so you can download it:

   ```bash
   LATEST=$(sudo ls -1t /var/backups/univault/*.dump | head -1); echo $LATEST
   sudo install -o deploy -g deploy -m 600 "$LATEST" "$LATEST.sha256" ~/
   ```

2. **On your own computer** (PowerShell), download it (replace the file name):

   ```
   scp deploy@univault-example.uksouth.cloudapp.azure.com:univault-20260101-023000.dump* .
   ```

3. Check the copy is identical: compare `Get-FileHash .\univault-...dump` (PowerShell)
   with the value in the `.sha256` file.
4. **On the server**, delete the temporary copy: `rm ~/univault-*.dump*`
5. Keep the copy in an **encrypted** place (e.g. a BitLocker-protected drive). It
   contains personal data, so treat it as carefully as the server.

### 16b. Restore test (do this at least once and record it for the report)

```bash
LATEST=$(sudo ls -1t /var/backups/univault/*.dump | head -1)
sudo -u postgres createdb univault_restore_test
sudo -u postgres pg_restore --no-owner --no-privileges -d univault_restore_test "$LATEST"
sudo -u postgres psql -d univault_restore_test -c "SELECT count(*) AS migrations FROM django_migrations;" \
                                               -c "SELECT count(*) AS audit_events FROM audit_auditevent;"
sudo -u postgres dropdb univault_restore_test       # clean up the scratch database
```

The counts should match the live database
(`sudo -u postgres psql -d univault -c "SELECT count(*) FROM audit_auditevent;"`).

## 17. Automatic security updates

**Why:** new security fixes for Ubuntu packages are installed every day without waiting for you (SR-18).

```bash
sudo install -o root -g root -m 644 $D/unattended-upgrades/20auto-upgrades /etc/apt/apt.conf.d/20auto-upgrades
sudo install -o root -g root -m 644 $D/unattended-upgrades/52univault-unattended-upgrades /etc/apt/apt.conf.d/
sudo unattended-upgrade --dry-run --debug 2>&1 | tail -20
systemctl list-timers apt-daily.timer apt-daily-upgrade.timer
```

The content of `/etc/apt/apt.conf.d/20auto-upgrades` is:

```
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::Download-Upgradeable-Packages "1";
APT::Periodic::AutocleanInterval "7";
```

(The same two main lines are also created by `sudo dpkg-reconfigure -plow unattended-upgrades` → *Yes*.)
Logs are in `/var/log/unattended-upgrades/`. When you log in and see
`*** System restart required ***`, run `sudo reboot`.

## 18. Lynis security audit

**Why:** an independent tool checks the whole server configuration and gives a hardening score, which is evidence for the testing chapter.

```bash
sudo lynis audit system | tee ~/lynis-after-$(date +%F).txt
sudo cp /var/log/lynis-report.dat ~/lynis-report-$(date +%F).dat
sudo chown deploy:deploy ~/lynis-*
grep -i "hardening index" /var/log/lynis.log | tail -1
```

Download the files with `scp` (as in step 16a) for your report. Compare the
*Hardening index* with the baseline from step 5, and look at the
*Warnings* and *Suggestions* sections – fix the ones that make sense and
explain in the report why you accepted the others.
(Ubuntu's Lynis package may be a little older than the newest release; that is fine for this coursework.)

## 19. Security checks for the testing chapter

Run these **from your own computer** unless stated otherwise.

| Test | Command | Expected result | SR |
|---|---|---|---|
| HTTP → HTTPS | `curl.exe -I http://<DNS name>/` | `301` to `https://...` | SR-12 |
| Security headers | `curl.exe -sI https://<DNS name>/accounts/login/` | HSTS, nosniff, DENY, same-origin, Permissions-Policy, no Nginx version in `Server:` | SR-12 |
| Old TLS refused | `openssl s_client -connect <DNS name>:443 -tls1_1` (on the server or WSL) | handshake fails | SR-12 |
| TLS grade | <https://www.ssllabs.com/ssltest/> | A or A+ | SR-12 |
| Login rate limit | PowerShell: `1..15 \| % { curl.exe -s -o NUL -w "%{http_code} " https://<DNS name>/accounts/login/ }` | about the first 6 are `200` (1 + burst of 5), the rest `429`; after that roughly 1 request every 6 s is allowed | SR-21, SR-03 |
| Open ports | `nmap -Pn <DNS name>` (from a network that is NOT your admin IP, e.g. phone hotspot) | only 80 and 443 open | SR-20 |
| WAF blocks SQLi | `curl.exe -s -o NUL -w "%{http_code}" "https://<DNS name>/accounts/login/?q=1%27%20OR%20%271%27=%271"` | `403` | WAF |
| Audit log append-only | step 10 output | `permission denied` | SR-15 |

**WAF off vs on (SQL injection test):**

```bash
sudo waf-mode detect      # WAF only logs, does not block
#   ... run your SQL injection tests: requests now reach Django ...
sudo tail -f /var/log/modsecurity/modsec_audit.log      # see what the WAF detected (Ctrl+C to stop)
sudo waf-mode on          # back to blocking - ALWAYS do this afterwards
```

`sudo waf-mode off` disables inspection completely if you need a "no WAF at all" baseline.

> Your own IP is in Fail2ban's `ignoreip`, so the rate-limit tests will not ban you.
> Only run attack tests against **your own** server.

## 20. Updating the app later

```bash
cd /srv/univault/app && git pull
/srv/univault/venv/bin/pip install -r requirements.txt
sudo univault-manage --migrate-role migrate
sudo -u postgres psql -f /srv/univault/app/deploy/postgresql/02-post-migrate-grants.sql
sudo univault-manage collectstatic --noinput
sudo systemctl restart univault-gunicorn
```

## 21. Save your student credit – STOP the VM when you are not using it

**Why:** the Azure for Students credit is only **$100**; a B2s VM left running 24/7 uses a large part of it every month.

* When you finish working, go to the portal → your VM → **Stop**. The status must
  become **Stopped (deallocated)**. Only *deallocated* VMs stop costing compute money.
* **Warning:** running `sudo shutdown` or `sudo poweroff` **inside** Ubuntu is **not** enough –
  the VM shows *Stopped* (not *deallocated*) and Azure **still charges** for it.
* Disks and the static public IP still cost a little while stopped – that is normal.
* Use **Auto-shutdown** (VM → *Operations* → *Auto-shutdown*) as a safety net.
* **Set a budget alert:** portal → **Cost Management + Billing** → **Budgets** → **Add**,
  e.g. a budget of $20/month with e-mail alerts at 50 %, 80 % and 100 %.
  Also check the remaining credit at <https://www.microsoftazuresponsorships.com/Balance>.
* When the coursework is marked, **delete the whole resource group** so nothing keeps costing money.

---

## Appendix A – Notes for the Django developer

These settings must match the server set-up above:

* `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` – Nginx sends this header.
* `ALLOWED_HOSTS` from `DJANGO_ALLOWED_HOSTS`; `CSRF_TRUSTED_ORIGINS = ["https://<DNS name>"]`.
* `SESSION_COOKIE_SECURE = True`, `CSRF_COOKIE_SECURE = True`.
* HSTS, X-Frame-Options, X-Content-Type-Options, Referrer-Policy and Permissions-Policy are set by
  **Nginx**; Nginx hides Django's copies (`proxy_hide_header`), so there are no duplicates.
  **Content-Security-Policy stays in Django.**
* `STATIC_ROOT = "/srv/univault/static"`, `STATIC_URL = "/static/"`.
* `MEDIA_ROOT = "/srv/univault/protected_media"`. Never expose `MEDIA_URL` through Nginx.
  Serve downloads with `X-Accel-Redirect: /protected/<path relative to MEDIA_ROOT>` after the
  permission check. Prefer `Content-Disposition: attachment` for risky file types.
* Upload limit: Nginx `client_max_body_size 20m`; set `DATA_UPLOAD_MAX_MEMORY_SIZE` / the form's
  file-size validator to 20 MB so the user gets a friendly error.
* Database login from `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
  (the `univault-manage --migrate-role` helper swaps `DB_USER`/`DB_PASSWORD` for migrations).
* The audit model's table must be named `audit_auditevent` (app label `audit`, model `AuditEvent`).
  Create audit rows with `objects.create()` / `save(force_insert=True)`; never update or delete them,
  and do not use `on_delete=CASCADE`/`SET_NULL` that would modify that table.
* `gunicorn` must be in `requirements.txt`.
* Write logs to stdout/stderr (they go to the systemd journal) – the app directory is read-only at runtime.

## Appendix B – Useful commands

```bash
sudo systemctl status nginx univault-gunicorn postgresql fail2ban --no-pager
journalctl -u univault-gunicorn -f           # live app log (Ctrl+C to stop)
sudo tail -f /var/log/nginx/univault.error.log
sudo ufw status verbose
sudo fail2ban-client status nginx-limit-req
sudo waf-mode status
systemctl list-timers
```
