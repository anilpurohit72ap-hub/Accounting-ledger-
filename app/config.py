import os
import warnings

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    SECRET_KEY = "dev-insecure-secret-change-me"
    warnings.warn("SECRET_KEY is not set; using an insecure development key.")
TOKEN_TTL_MINUTES = int(os.getenv("TOKEN_TTL_MINUTES", "720"))
