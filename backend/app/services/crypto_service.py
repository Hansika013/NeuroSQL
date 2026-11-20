"""Symmetric encryption for secrets we must be able to read back.

Database-connection passwords cannot be hashed the way user passwords are —
NeuroSQL has to present them to MySQL/PostgreSQL on every reconnect — so they
are encrypted at rest with a key derived from SECRET_KEY instead of being
stored as plaintext.
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

_PREFIX = 'enc:'


def _fernet() -> Fernet:
    secret = os.getenv('SECRET_KEY', 'dev-secret-key')
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode('utf-8')).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    if value is None:
        return None
    if value == '':
        return ''
    return _PREFIX + _fernet().encrypt(value.encode('utf-8')).decode('ascii')


def decrypt_secret(value: str) -> str:
    """Decrypt a stored secret.

    Rows written before encryption existed (and rows written under a different
    SECRET_KEY) are returned as-is rather than raising, so an existing install
    keeps working instead of losing every saved connection at once.
    """
    if not value:
        return value
    if not value.startswith(_PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(_PREFIX):].encode('ascii')).decode('utf-8')
    except InvalidToken:
        return ''
