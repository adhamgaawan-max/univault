"""Creates a .env file for running UniVault locally, with new random keys (SR-17: no secrets in the code)."""
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

env = Path(__file__).resolve().parent / ".env"
if env.exists():
    raise SystemExit(".env already exists, nothing changed.")

env.write_text("\n".join([
    "# local development only, never commit this file",
    f"DJANGO_SECRET_KEY={secrets.token_urlsafe(64)}",
    "DJANGO_DEBUG=True",
    "DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1",
    f"FIELD_ENCRYPTION_KEY={Fernet.generate_key().decode()}",
    f"AUDIT_HMAC_KEY={secrets.token_urlsafe(48)}",
    "",
]), encoding="utf-8")
print("Created .env with new random keys.")
