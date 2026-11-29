"""Encrypted model field (SR-14).

Values are encrypted with Fernet (AES in CBC mode plus an HMAC) using FIELD_ENCRYPTION_KEY, which is
held in the environment file and never in the database, so a copied database shows only ciphertext.
"""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models


def _fernet():
    return Fernet(settings.FIELD_ENCRYPTION_KEY.encode())


class EncryptedTextField(models.TextField):
    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value in (None, ""):
            return value
        return _fernet().encrypt(value.encode()).decode()

    def from_db_value(self, value, expression, connection):
        if value in (None, ""):
            return value
        try:
            return _fernet().decrypt(value.encode()).decode()
        except InvalidToken as exc:
            # Fail loudly: returning a placeholder would let a later save overwrite the real data.
            raise ValueError("Encrypted field could not be decrypted (wrong FIELD_ENCRYPTION_KEY?)") from exc
