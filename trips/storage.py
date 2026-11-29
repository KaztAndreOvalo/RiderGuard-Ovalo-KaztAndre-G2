"""
Private, encrypted storage for trip receipt photos (fixes PD2 issue ISS-02).

- Files are written to PRIVATE_MEDIA_ROOT, which is NOT under MEDIA_URL, so the
  web server never serves them directly.
- File contents are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) using
  RECEIPT_ENCRYPTION_KEY from .env before they touch the disk.
- The only way to see a receipt is trips.views.receipt_image, which checks that
  the user owns the trip (or is an admin) and decrypts on the fly.
"""

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage


@lru_cache(maxsize=1)
def _fernet():
    key = getattr(settings, "RECEIPT_ENCRYPTION_KEY", "") or ""
    if not key:
        # Fallback so a fresh clone still works: derive a stable key from SECRET_KEY.
        digest = hashlib.sha256(("receipts:" + settings.SECRET_KEY).encode()).digest()
        key = base64.urlsafe_b64encode(digest).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


class EncryptedFileSystemStorage(FileSystemStorage):
    def __init__(self, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_MEDIA_ROOT)
        kwargs.setdefault("base_url", None)  # no public URL
        super().__init__(**kwargs)

    def _save(self, name, content):
        content.seek(0)
        encrypted = _fernet().encrypt(content.read())
        return super()._save(name, ContentFile(encrypted))

    def url(self, name):
        raise ValueError("Receipt photos are private; use the trips:receipt view.")

    def read_decrypted(self, name):
        with super().open(name, "rb") as fh:
            data = fh.read()
        try:
            return _fernet().decrypt(data)
        except InvalidToken as exc:
            raise ValueError("Receipt could not be decrypted (wrong RECEIPT_ENCRYPTION_KEY?)") from exc


def receipt_storage():
    return EncryptedFileSystemStorage()
