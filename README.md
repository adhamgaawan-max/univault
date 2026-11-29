# UniVault

A secure learning management system (LMS) for the fictional Simpsons University, built for the
KH6000CMD Security coursework by Adham Sameh Gaawan (2500813).

UniVault is deliberately simple in features and strict in security. Every control is linked to a
security requirement (SR-01 to SR-23) in the report.

## Features

- Login with a password **and** an authenticator-app code (2FA) for every user
- Eight roles covering every university position, each limited to its own scope
- Modules, enrolments, learning materials, assignments and submissions
- Grading with separation of duties: lecturers mark, a different Academic Manager approves and releases
- Announcements and discussion forums (HTML sanitised)
- Registry tools: student accounts, enrolment, password and 2FA resets, deadline extensions
- Security dashboard: failed logins, lockouts, denied access, hash-chained audit log, personal data export

## Folder structure

```
univault/
├── univault/        Django settings and URLs (all security settings are tagged with their SR number)
├── core/            roles and scope checks, security middleware, home and policy pages
├── accounts/        users, encrypted profile fields, 2FA, Registry and System Administrator tools
├── learning/        modules, materials, assignments, submissions, grades, forums, secure uploads
├── audit/           hash-chained audit log, security dashboard
├── templates/       base layout and error pages
├── static/          Bootstrap (served locally) and site CSS
├── deploy/          server hardening files and DEPLOY.md (step-by-step deployment guide)
└── smoke_test.py    end-to-end security checks
```

## Running it locally (Windows)

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```

Create a `.env` file next to `manage.py` (never commit it):

```
DJANGO_SECRET_KEY=<a long random string>
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
FIELD_ENCRYPTION_KEY=<output of: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
```

Then set up the database, create the demo accounts and start the server:

```bash
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py seed_demo --totp
.venv/Scripts/python manage.py runserver
```

`seed_demo` creates demo modules and one test account per role. Their random passwords and 2FA
secrets are written only to `demo_credentials.local.txt`, which Git ignores. Add a secret to an
authenticator app with "enter a setup key", or log in without `--totp` and scan the QR code shown.

| Account | Role and scope |
|---|---|
| sysadmin | System Administrator |
| security | Security & Compliance Officer |
| registry | Registry Staff |
| manager1 | Academic Manager (department) and Teaching Staff on CS202 |
| manager2 | Academic Manager (department) |
| lecturer1, ta1 | Teaching Staff on CS201 |
| librarian | Teaching Staff on the library area |
| examiner | Reviewer on CS201, expires after 60 days |
| advisor | Reviewer for student1 (advisee) |
| student1, student2 | Students |

## Security checks

```bash
.venv/Scripts/python smoke_test.py
.venv/Scripts/python manage.py verify_audit
.venv/Scripts/python manage.py check --deploy
```

## Deployment

See `deploy/DEPLOY.md` for deployment on an Azure Ubuntu 24.04 VM with Nginx, ModSecurity and the
OWASP Core Rule Set, PostgreSQL 16, Gunicorn, UFW, Fail2ban and Let's Encrypt.
