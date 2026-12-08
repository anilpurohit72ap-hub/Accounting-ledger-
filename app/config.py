import os
import secrets
import time
from pathlib import Path

def _database_url() -> str:
    """Hosts such as Render, Railway, Heroku and Supabase give postgres:// or postgresql:// addresses;
    SQLAlchemy needs to be told to use the psycopg 3 driver that this app installs."""
    url = os.getenv("DATABASE_URL", "sqlite:///./ledger.db").strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
# Public address of the app, used in emails and payment-link webhooks. Render sets RENDER_EXTERNAL_URL
# and Railway sets RAILWAY_PUBLIC_DOMAIN, so APP_URL can be left out there.
APP_URL = (os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL")
           or (f"https://{os.environ['RAILWAY_PUBLIC_DOMAIN']}" if os.getenv("RAILWAY_PUBLIC_DOMAIN") else "")
           or "http://localhost:8000").rstrip("/")
TOKEN_TTL_MINUTES = int(os.getenv("TOKEN_TTL_MINUTES", "720"))


def _load_secret_key() -> str:
    """Use SECRET_KEY if set. Otherwise create a random key once and keep it in a private file,
    so a forgotten setting never falls back to a guessable key and all workers share one key."""
    key = os.getenv("SECRET_KEY")
    if key:
        if len(key) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters")
        return key
    if os.getenv("REQUIRE_SECRET_KEY") == "1":
        # On hosts whose disk is wiped at each deploy a generated key would change, signing everyone
        # out and making stored gateway keys and two-step secrets unreadable.
        raise RuntimeError("Set SECRET_KEY (at least 32 random characters) in the host's environment settings")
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
