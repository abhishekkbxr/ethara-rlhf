import os

# Provide defaults so importing base settings does not fail in local/CI test runs.
os.environ.setdefault("DBNAME", "creatorhunt")
os.environ.setdefault("DBUSER", "creatorhunt")
os.environ.setdefault("DBPASSWORD", "creatorhunt")
os.environ.setdefault("DBHOST", "localhost")
os.environ.setdefault("DBPORT", "5432")

from .settings import *  # noqa: F401,F403


# Use sqlite for fast, isolated tests.
#todo: Some legacy migrations include PostgreSQL-specific SQL; prefer adapter-safe migrations for long-term cross-db test portability.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "test_db.sqlite3",
    }
}

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Make async tasks deterministic in tests.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Avoid external cache requirements in tests.
CACHEOPS_ENABLED = False
CACHEOPS = {}
