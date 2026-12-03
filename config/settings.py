"""
Django settings for the Pro Clubs league site.

Anything that differs between your laptop and Vercel (secret key, database,
debug mode) comes from environment variables, or from a local .env file.
That way the exact same code runs everywhere.
"""
import os
import sys
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Read a .env file if there is one (your laptop). On Vercel the variables
# are set in the dashboard instead, so there is no .env file there.
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    """Environment variable -> True/False ("1", "true", "yes", "on" mean True)."""
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    """Comma separated environment variable -> clean Python list."""
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DEBUG", False)

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1,.vercel.app")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "https://*.vercel.app")

# Vercel sits in front of Django and talks to it over plain HTTP; this header
# tells Django the visitor actually used HTTPS.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

# ---------------------------------------------------------------------------
# Apps
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "league",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves the CSS (and the admin's CSS) without a separate server
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Adds league_name and the season list to every page
                "league.context_processors.league",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database
# No DATABASE_URL -> a local SQLite file (good for testing on your laptop).
# DATABASE_URL set -> that database (your Neon Postgres in production).
#
# `python manage.py test` ALWAYS uses SQLite, even when DATABASE_URL points at
# Neon: tests then run in seconds, work offline, and can never touch real data.
# ---------------------------------------------------------------------------
RUNNING_TESTS = len(sys.argv) > 1 and sys.argv[1] == "test"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL and not RUNNING_TESTS:
    DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=0)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Time: matches are 21:00 GMT. Accra is GMT all year (no daylight saving),
# so every time on the site is shown in GMT.
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Accra"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files (CSS). WHITENOISE_USE_FINDERS lets WhiteNoise serve them straight
# from the app folders, so Vercel doesn't need a collectstatic build step.
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Staff log in through the admin login page
LOGIN_URL = "/admin/login/"

# ---------------------------------------------------------------------------
# League settings
# ---------------------------------------------------------------------------
LEAGUE_NAME = os.environ.get("LEAGUE_NAME", "Sunday League")

# EA Pro Clubs API. common-gen5 = PS5 / Xbox Series / PC, nx = Switch.
EA_DEFAULT_PLATFORM = os.environ.get("EA_PLATFORM", "common-gen5")
# League games between two clubs are club friendlies on EA's side.
EA_MATCH_TYPES = env_list("EA_MATCH_TYPES", "friendlyMatch")
# How far before / after the scheduled kick-off an EA match may be and still
# count for that fixture (teams sometimes start early or late).
EA_MATCH_WINDOW_BEFORE_HOURS = int(os.environ.get("EA_MATCH_WINDOW_BEFORE_HOURS", "3"))
EA_MATCH_WINDOW_AFTER_HOURS = int(os.environ.get("EA_MATCH_WINDOW_AFTER_HOURS", "12"))
EA_TIMEOUT_SECONDS = int(os.environ.get("EA_TIMEOUT_SECONDS", "8"))

# Secret key for the automatic import URL (/control/cron-import/). Empty = turned off.
IMPORT_KEY = os.environ.get("IMPORT_KEY", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}