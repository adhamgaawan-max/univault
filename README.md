# UniVault

A secure learning management system (LMS) for the fictional Simpsons University, built for the KH6000CMD
Security coursework by Adham Sameh Gaawan (2500813).

The features are kept simple on purpose; the focus is the security. Security-related code is tagged with the
requirement it implements (SR-01 to SR-24), as listed in Section 4.3 of the report.

## What it does

- Login with a password and an authenticator app code (2FA) for every user, with account lockout
- Eight roles, each limited to its own scope; privileged roles need a second person's approval
- Modules, materials, assignments and submissions with checked uploads
- Grading with separation of duties: a lecturer marks, a different Academic Manager approves and releases
- Announcements and forums (HTML sanitised)
- Registry tools: student accounts, enrolment, resets and deadline extensions
- Security dashboard with a tamper-evident audit log and personal data export

## Folders

| Folder | Contents |
|---|---|
| `univault/` | settings and URLs |
| `core/` | roles and scope checks, security middleware, home and policy pages |
| `accounts/` | users, encrypted profile fields, 2FA, Registry and System Administrator tools |
| `learning/` | modules, assignments, submissions, grades, forums and secure uploads |
| `audit/` | audit log and security dashboard |
| `templates/`, `static/` | base layout, error pages, Bootstrap (served locally because of the CSP) |
| `deploy/` | server hardening files and `DEPLOY.md`, the Azure deployment guide |
| `smoke_test.py` | 39 automated security checks |

## Running it locally

Needs Python 3.12 or 3.13. Run these in the `univault` folder (the one with `manage.py`).

Windows (PowerShell):

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python make_local_env.py
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo --totp
.venv\Scripts\python manage.py runserver
```

Linux or macOS: the same commands with `python3 -m venv .venv` and `.venv/bin/python` instead.

Then open http://127.0.0.1:8000. Locally the app uses SQLite instead of PostgreSQL, and there is no Nginx or WAF
(those are only on the server, see `deploy/`).

- `make_local_env.py` creates a `.env` file with new random keys. It is ignored by Git.
- `seed_demo` creates demo modules and one test account per role. Their passwords and 2FA setup keys are written
  to `demo_credentials.local.txt` (also ignored by Git). To log in, add the account's setup key to an authenticator
  app (Microsoft or Google Authenticator: add account, enter a setup key) and type the 6-digit code it shows.

| Account | Role |
|---|---|
| sysadmin | System Administrator |
| security | Security & Compliance Officer |
| registry | Registry Staff |
| manager1, manager2 | Academic Manager (manager1 also teaches CS202) |
| lecturer1, ta1 | Teaching Staff on CS201 |
| librarian | Teaching Staff for the library area |
| examiner | Reviewer for CS201, expires after 60 days |
| advisor | Reviewer for student1 only |
| student1, student2 | Students |

## Security checks

```
.venv\Scripts\python smoke_test.py
.venv\Scripts\python manage.py verify_audit
.venv\Scripts\python manage.py check --deploy
```

`smoke_test.py` runs on a temporary copy of the database, so it doesn't change the demo data. `check --deploy` shows
warnings locally because debug mode is on; on the server it reports no issues.
