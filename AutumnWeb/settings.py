from pathlib import Path
import environ
import os
from corsheaders.defaults import default_headers

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()

# Load env vars from .env if present (prefer BASE_DIR/.env).
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(env_file=str(env_file), overwrite=True)
else:
    environ.Env.read_env(overwrite=True)

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = env("SECRET_KEY")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env.bool("DEBUG", default=False)

# AWS/S3 media storage settings.
# Set USE_S3=FALSE to force local media storage even if bucket env vars are present.
AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID", default="")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY", default="")
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", default="")
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", default="eu-north-1")
AWS_S3_ENDPOINT_URL = env(
    "AWS_S3_ENDPOINT_URL",
    default=f"https://s3.{AWS_S3_REGION_NAME}.amazonaws.com",
)
AWS_S3_SIGNATURE_VERSION = "s3v4"
AWS_S3_FILE_OVERWRITE = False  # don't overwrite user uploaded files
AWS_DEFAULT_ACL = None
AWS_QUERYSTRING_AUTH = env.bool("AWS_QUERYSTRING_AUTH", default=True)
AWS_S3_CUSTOM_DOMAIN = env("AWS_S3_CUSTOM_DOMAIN", default="")
AWS_LOCATION = env("AWS_LOCATION", default="")
USE_S3 = env.bool("USE_S3", default=bool(AWS_STORAGE_BUCKET_NAME))

STORAGES = {
    "default": {
        "BACKEND": (
            "storages.backends.s3boto3.S3Boto3Storage"
            if USE_S3
            else "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# Comma-separated host allowlist, e.g. "autumn.example.com,localhost".
# Defaults to "*" so existing deployments keep working; set it on the PaaS.
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["*"])

# Browser Web Push is deliberately optional.  A deployment can run all timer
# functionality without push credentials; the dispatcher will mark due work
# unavailable instead of retrying it forever.
PUSH_VAPID_PUBLIC_KEY = env("PUSH_VAPID_PUBLIC_KEY", default="").strip()
PUSH_VAPID_PRIVATE_KEY = env("PUSH_VAPID_PRIVATE_KEY", default="").strip()
PUSH_VAPID_SUBJECT = env("PUSH_VAPID_SUBJECT", default="").strip()
PUSH_WEBPUSH_TIMEOUT = env.float("PUSH_WEBPUSH_TIMEOUT", default=10.0)
PUSH_MAX_ATTEMPTS = env.int("PUSH_MAX_ATTEMPTS", default=5)
PUSH_RETRY_BASE_SECONDS = env.int("PUSH_RETRY_BASE_SECONDS", default=30)

# Cosine cutoff for "Related" Sessions search results; see
# scripts/semantic_search_eval.py for how to choose it.
SEMANTIC_SEARCH_MIN_SIMILARITY = env.float("SEMANTIC_SEARCH_MIN_SIMILARITY", default=0.45)
# Re-embed an account's changed records in a background thread of the web
# process shortly after edits; off leaves it to ``manage.py embed_sessions``.
SEMANTIC_SYNC_ON_WRITE = env.bool("SEMANTIC_SYNC_ON_WRITE", default=True)
PUSH_CLAIM_LEASE_SECONDS = env.int("PUSH_CLAIM_LEASE_SECONDS", default=120)
# Opt-in in-process dispatcher thread.  Off by default: the bounded
# ``dispatch_timer_reminders`` cron command stays the alternative delivery path.
RUN_REMINDER_DISPATCHER = env.bool("RUN_REMINDER_DISPATCHER", default=False)
# Completed notification diagnostics only; 0 disables retention cleanup.
NOTIFICATION_HISTORY_RETENTION_DAYS = env.int("NOTIFICATION_HISTORY_RETENTION_DAYS", default=90)
NOTIFICATION_HISTORY_CLEANUP_BATCH_SIZE = env.int("NOTIFICATION_HISTORY_CLEANUP_BATCH_SIZE", default=100)
# The in-process dispatcher sleeps until persisted work is due and is woken by
# local commits.  This infrequent rescan is the durable fallback for writes
# performed by another process or via bulk SQL, which do not emit local model
# signals.  The dispatcher enforces a five-minute minimum so an idle Neon Free
# database always has a real scale-to-zero window.
PUSH_DISPATCH_SAFETY_RESCAN_SECONDS = env.float(
    "PUSH_DISPATCH_SAFETY_RESCAN_SECONDS", default=900.0
)
PUSH_ALLOWED_ENDPOINT_SUFFIXES = tuple(
    suffix.strip().lower().lstrip(".")
    for suffix in env.list(
        "PUSH_ALLOWED_ENDPOINT_SUFFIXES",
        default=[
            "fcm.googleapis.com",
            "push.services.mozilla.com",
            "notify.windows.com",
            "push.apple.com",
        ],
    )
    if suffix.strip()
)

# Single-user install: registration is closed unless explicitly enabled.
ALLOW_REGISTRATION = env.bool("ALLOW_REGISTRATION", default=False)

# Use SMTP when configured; local development prints mail to the console.
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Autumn <noreply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default=(
        "django.core.mail.backends.smtp.EmailBackend"
        if EMAIL_HOST
        else "django.core.mail.backends.console.EmailBackend"
    ),
)

# Application definition

INSTALLED_APPS = [
    "core.apps.CoreConfig",
    "users.apps.UsersConfig",
    "llm_insights.apps.LlmInsightsConfig",
    "django.contrib.admin",
    "django.contrib.auth",
    "corsheaders",
    "rest_framework",
    "rest_framework.authtoken",
    "oauth2_provider",
    "drf_spectacular",
    "storages",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.github",
    "allauth.socialaccount.providers.google",
    "django_cleanup.apps.CleanupConfig",  # delete old files and images on file field and imagefield update/delete
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.BasicAuthentication",
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_SCHEMA_CLASS": "core.api_v2.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Autumn API v2",
    "VERSION": "2.0.0",
    "ENUM_NAME_OVERRIDES": {
        "FilterUnitEnum": [
            "days",
            "weeks",
            "months",
            "years",
            "month_to_date",
            "quarter_to_date",
            "year_to_date",
        ],
        "LunaEffortEnum": ["low", "medium", "high", "xhigh", "max"],
        "ProjectStatusEnum": ["active", "paused", "complete", "archived"],
        "ReportHierarchyKindEnum": ["subproject", "residual"],
        "TimerReminderModeEnum": ["after", "at", "interval"],
    },
    "PREPROCESSING_HOOKS": ["core.api_v2.schema.v2_endpoints_only"],
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "core.api_v2.schema.mark_mcp_operations",
        "core.api_v2.schema.relax_conditional_fields",
    ],
}


AUTHENTICATION_BACKENDS = [
    "users.auth_backends.EmailOrUsernameModelBackend",  # use email or username to login
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # for serving static files in production
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "users.middleware.UserTimezoneMiddleware",
    "core.api_v2.middleware.V2ErrorEnvelopeMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=[
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "https://fingolfin7.github.io",
    ],
)
CORS_ALLOW_CREDENTIALS = env.bool("CORS_ALLOW_CREDENTIALS", default=True)
CORS_ALLOW_HEADERS = (*default_headers, "if-match")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=CORS_ALLOWED_ORIGINS)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",  # was running into issues with PickleCache due to thread locking
        "LOCATION": "unique-snowflake",
    },
    "insights_session_data": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "insights-session-data",
        "TIMEOUT": 180,
        "OPTIONS": {"MAX_ENTRIES": 4},
    },
}

ROOT_URLCONF = "AutumnWeb.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.static_version",
                "core.context_processors.active_context",
                "users.context_processors.auth_features",
            ],
        },
    },
]

WSGI_APPLICATION = "AutumnWeb.wsgi.application"

# Prefer a single DATABASE_URL in production, e.g.
#   postgres://USER:PASSWORD@HOST:5432/DBNAME
# Fallback to discrete env vars or finally SQLite for local/dev.
DATABASE_URL = env("DATABASE_URL", default="")

if DATABASE_URL:
    DATABASES = {"default": env.db("DATABASE_URL")}
else:
    POSTGRES_NAME = env("POSTGRES_DB", default="")
    POSTGRES_USER = env("POSTGRES_USER", default="")
    POSTGRES_PASSWORD = env("POSTGRES_PASSWORD", default="")
    POSTGRES_HOST = env("POSTGRES_HOST", default="")
    POSTGRES_PORT = env("POSTGRES_PORT", default="5432")

    if POSTGRES_NAME and POSTGRES_USER and POSTGRES_PASSWORD and POSTGRES_HOST:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": POSTGRES_NAME,
                "USER": POSTGRES_USER,
                "PASSWORD": POSTGRES_PASSWORD,
                "HOST": POSTGRES_HOST,
                "PORT": POSTGRES_PORT,
            }
        }
    else:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": BASE_DIR / "db.sqlite3",
            }
        }

# Keep DB connections open a bit (helps in production). Set to 0 to disable.
# Django reads this value from the database alias, not as a top-level setting.
DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)

# Transaction-pooled PostgreSQL connections can't preserve Django's named
# server-side cursors between fetches. Neon identifies pooled connections with
# a ``-pooler`` hostname; allow an explicit environment value to override the
# safe automatic default for other deployments.
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    database_host = str(DATABASES["default"].get("HOST", "")).lower()
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = env.bool(
        "DISABLE_SERVER_SIDE_CURSORS",
        default="-pooler." in database_host,
    )

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Logging
#
# Render captures stdout/stderr and makes those streams searchable. Keep file
# logging as a local convenience, but do not make production diagnostics depend
# on an ephemeral filesystem.
LOG_LEVEL = env("LOG_LEVEL", default="INFO").upper()
ROOT_LOG_LEVEL = (
    LOG_LEVEL if LOG_LEVEL in {"WARNING", "ERROR", "CRITICAL"} else "WARNING"
)
LOG_TO_FILES = env.bool(
    "LOG_TO_FILES",
    default=not env.bool("RENDER", default=False),
)
LOG_DIR = BASE_DIR / "Logs"

LOG_HANDLERS = {
    "console": {
        "level": LOG_LEVEL,
        "class": "logging.StreamHandler",
        "stream": "ext://sys.stdout",
        "formatter": "structured",
    },
}
APP_LOG_HANDLERS = ["console"]
MODEL_LOG_HANDLERS = ["console"]

if LOG_TO_FILES:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    LOG_HANDLERS.update(
        {
            "main": {
                "level": LOG_LEVEL,
                "class": "concurrent_log_handler.ConcurrentRotatingFileHandler",
                "filename": LOG_DIR / "main.log",
                "maxBytes": 0.5 * 1024 * 1024,
                "backupCount": 5,
                "formatter": "structured",
            },
            "models": {
                "level": LOG_LEVEL,
                "class": "concurrent_log_handler.ConcurrentRotatingFileHandler",
                "filename": LOG_DIR / "models.log",
                "maxBytes": 0.5 * 1024 * 1024,
                "backupCount": 5,
                "formatter": "structured",
            },
        }
    )
    APP_LOG_HANDLERS.append("main")
    MODEL_LOG_HANDLERS.append("models")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "format": (
                "timestamp=%(asctime)s level=%(levelname)s logger=%(name)s "
                "module=%(module)s message=%(message)s"
            ),
            "datefmt": "%Y-%m-%dT%H:%M:%S%z",
        },
    },
    "handlers": LOG_HANDLERS,
    "root": {
        "handlers": ["console"],
        # Keep unexpected third-party chatter out of production while still
        # surfacing warnings and errors from libraries without dedicated rules.
        "level": ROOT_LOG_LEVEL,
    },
    "loggers": {
        "AutumnWeb": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "core": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "users": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "llm_insights": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "main": {
            "handlers": APP_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "models": {
            "handlers": MODEL_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}

# Email the owner about new errors (core/error_alerts.py): ERROR_ALERT_EMAILS,
# or every superuser when it is empty.
ERROR_ALERT_EMAILS = env.list("ERROR_ALERT_EMAILS", default=[])
if env.bool("ERROR_ALERTS", default=bool(EMAIL_HOST) and not DEBUG):
    LOG_HANDLERS["alerts"] = {"level": "ERROR", "class": "core.error_alerts.ErrorAlertHandler"}
    for _logger in (LOGGING["root"], *LOGGING["loggers"].values()):
        _logger["handlers"] = [*_logger["handlers"], "alerts"]

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Europe/Prague"

USE_I18N = True

USE_TZ = True

# Development only: load the React app from Vite's dev server (hot reload)
# instead of the built bundle in core/static/app/. Example: http://localhost:5173
VITE_DEV_SERVER = env("VITE_DEV_SERVER", default="")

STATIC_URL = "/static/"
# Vite puts a content hash in every file name under app/assets/, so browsers
# and the CDN may keep those indefinitely; everything else stays at 60 s.
WHITENOISE_IMMUTABLE_FILE_TEST = r"^/static/app/assets/"
STATIC_ROOT = os.path.join(BASE_DIR, "static" if not DEBUG else "staticfiles")

MEDIA_ROOT = env("MEDIA_ROOT", default=os.path.join(BASE_DIR, "media"))

MEDIA_URL = "/media/"

# If True, the Django app will serve user-uploaded media itself (even when DEBUG=False).
# Useful for small deployments on PaaS with a persistent disk.
SERVE_MEDIA = env.bool("SERVE_MEDIA", default=False)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_REDIRECT_URL = "home"
LOGIN_URL = "login"

# One public MCP endpoint for all clients. Tokens are issued after account consent.
MCP_ORIGIN = env("MCP_ORIGIN", default="https://autumn-lg0b.onrender.com").rstrip("/")
MCP_RESOURCE = MCP_ORIGIN + "/mcp"
OAUTH2_PROVIDER_APPLICATION_MODEL = "oauth2_provider.Application"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Browsers send the login and CSRF cookies over HTTPS only, and remember to
# use HTTPS for this host. On by default outside DEBUG; a deployment served
# over plain HTTP (a LAN box) sets SECURE_COOKIES=FALSE or nobody can sign in.
SECURE_COOKIES = env.bool("SECURE_COOKIES", default=not DEBUG)
SESSION_COOKIE_SECURE = SECURE_COOKIES
CSRF_COOKIE_SECURE = SECURE_COOKIES
SECURE_HSTS_SECONDS = env.int(
    "SECURE_HSTS_SECONDS", default=30 * 24 * 60 * 60 if SECURE_COOKIES else 0
)
OAUTH2_PROVIDER = {
    "OIDC_ISS_ENDPOINT": MCP_ORIGIN,
    "SCOPES": {"autumn:read": "Read the selected Autumn accounts", "autumn:write": "Change records in the selected Autumn accounts"},
    "DEFAULT_SCOPES": ["autumn:read", "autumn:write"],
    "PKCE_REQUIRED": True,
    "REQUEST_APPROVAL_PROMPT": "force",
    "ACCESS_TOKEN_EXPIRE_SECONDS": 3600,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 300,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 90 * 86400,
    "ROTATE_REFRESH_TOKEN": True,
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "ALLOWED_REDIRECT_URI_SCHEMES": ["https"],
    "OAUTH2_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OAUTH2_GRANT_TYPES_SUPPORTED": ["authorization_code", "refresh_token"],
    "OAUTH2_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED": ["none", "client_secret_basic", "client_secret_post"],
    "DCR_ENABLED": True,
    "DCR_REGISTRATION_PERMISSION_CLASSES": ["oauth2_provider.dcr.AllowAllDCRPermission"],
    "CIMD_ENABLED": True,
    "CIMD_METADATA_FETCHER": "core.mcp_oauth.MCPMetadataFetcher",
    # Refresh also requires the user's live, unexpired MCP consent and an active account.
    "OAUTH2_VALIDATOR_CLASS": "core.mcp_oauth.MCPOAuth2Validator",
    "OAUTH2_PROTECTED_RESOURCE_IDENTIFIER": MCP_RESOURCE,
    "OAUTH2_PROTECTED_RESOURCE_AUTHORIZATION_SERVERS": [MCP_ORIGIN],
    "OAUTH2_PROTECTED_RESOURCE_NAME": "Autumn MCP",
    "OAUTH2_PROTECTED_RESOURCE_BEARER_METHODS_SUPPORTED": ["header"],
    **{key: True for key in [
        "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT", "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT",
        "COMPLIANT_BCP_RFC9700_PKCE_METHOD", "COMPLIANT_BCP_RFC9700_PKCE_REQUIRED",
        "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT", "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS",
        "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE", "COMPLIANT_BCP_RFC9700_REFRESH_TOKEN",
        "COMPLIANT_BCP_RFC9700_REDIRECT_URI_SCHEME", "COMPLIANT_BCP_RFC9700_REDIRECT_URI_MATCHING",
    ]},
}

# Optional social authentication. Provider credentials live in the deployment
# environment rather than the database, so database backups do not contain
# OAuth client secrets.
GOOGLE_OAUTH_CLIENT_ID = env("GOOGLE_OAUTH_CLIENT_ID", default="")
GOOGLE_OAUTH_CLIENT_SECRET = env("GOOGLE_OAUTH_CLIENT_SECRET", default="")
GITHUB_OAUTH_CLIENT_ID = env("GITHUB_OAUTH_CLIENT_ID", default="")
GITHUB_OAUTH_CLIENT_SECRET = env("GITHUB_OAUTH_CLIENT_SECRET", default="")

GOOGLE_AUTH_ENABLED = bool(GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET)
GITHUB_AUTH_ENABLED = bool(GITHUB_OAUTH_CLIENT_ID and GITHUB_OAUTH_CLIENT_SECRET)

ACCOUNT_ADAPTER = "users.adapters.AutumnAccountAdapter"
SOCIALACCOUNT_ADAPTER = "users.adapters.AutumnSocialAccountAdapter"
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_EMAIL_REQUIRED = True
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_QUERY_EMAIL = True
SOCIALACCOUNT_STORE_TOKENS = False
ACCOUNT_EMAIL_VERIFICATION = "none"

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["openid", "profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "OAUTH_PKCE_ENABLED": True,
    },
    # This is the minimum scope needed when a GitHub user keeps their primary
    # email private; no repository or organization access is requested.
    "github": {"SCOPE": ["user:email"]},
}
if GOOGLE_AUTH_ENABLED:
    SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
        "client_id": GOOGLE_OAUTH_CLIENT_ID,
        "secret": GOOGLE_OAUTH_CLIENT_SECRET,
        "key": "",
    }
if GITHUB_AUTH_ENABLED:
    SOCIALACCOUNT_PROVIDERS["github"]["APP"] = {
        "client_id": GITHUB_OAUTH_CLIENT_ID,
        "secret": GITHUB_OAUTH_CLIENT_SECRET,
        "key": "",
    }

# Test-only overrides. PBKDF2's slowness is a security feature in production but
# dominates test runtime (~1.4s per test for create_user/login), so use MD5 there.
import sys

TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
