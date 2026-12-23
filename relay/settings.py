import os
from pathlib import Path
from cryptography.fernet import Fernet
from .db import Session, SettingRow

KEYS = {"GROQ_API_KEY", "GROQ_MODEL", "GITHUB_TOKEN", "GMAIL_CLIENT_ID",
        "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN"}


def cipher():
    key = os.getenv("RELAY_CREDENTIAL_KEY")
    if not key:
        path = Path(os.getenv("RELAY_CREDENTIAL_KEY_FILE", ".relay-key"))
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as stream:
                stream.write(Fernet.generate_key())
        key = path.read_bytes()
    return Fernet(key)


def configured(key, default=""):
    with Session() as db:
        row = db.get(SettingRow, key)
    return cipher().decrypt(row.value.encode()).decode() if row else os.getenv(key, default)


def set_value(key, value):
    with Session.begin() as db:
        row = db.get(SettingRow, key)
        if value:
            db.merge(SettingRow(key=key, value=cipher().encrypt(value.encode()).decode()))
        elif row:
            db.delete(row)
