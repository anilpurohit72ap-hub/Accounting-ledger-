import os
import secrets
import time
from pathlib import Path

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
TOKEN_TTL_MINUTES = int(os.getenv("TOKEN_TTL_MINUTES", "720"))


def _load_secret_key() -> str:
    """Use SECRET_KEY if set. Otherwise create a random key once and keep it in a private file,
    so a forgotten setting never falls back to a guessable key and all workers share one key."""
    key = os.getenv("SECRET_KEY")
    if key:
        if len(key) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters")
        return key
    path = Path(os.getenv("SECRET_KEY_FILE", ".secret_key"))
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    for _ in range(50):  # another worker may still be writing the file
        key = path.read_text().strip()
        if key:
            return key
        time.sleep(0.05)
    raise RuntimeError(f"{path} is empty; delete it or set SECRET_KEY")


SECRET_KEY = _load_secret_key()
