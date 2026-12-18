"""Настройки «Канона». Секреты и адреса — только из переменных окружения, в репозиторий не попадают."""

import os
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("KANON_DEBUG", "0") == "1"
ON_VERCEL = os.environ.get("VERCEL") == "1"
# Vercel: чего не хватает в настройках проекта. Сайт тогда показывает только страницу «Настройка не завершена»
# со списком (core.middleware.setup_required) — владелец и помощник видят причину по адресу сайта, без журналов.
SETUP_MISSING = []
SETUP_DB_SIMILAR = []
# Подсказка на странице «Настройка не завершена»: окружение Vercel и имена переменных с «KANON» (без значений) —
# так видна опечатка в имени или переменная, сохранённая не для того окружения.
SETUP_ENV = os.environ.get("VERCEL_ENV", "")
SETUP_KANON_NAMES = sorted(repr(n) for n in os.environ if "KANON" in n.upper())
if ON_VERCEL:
    from kanon.dburl import find as _find_db

    if not _find_db(os.environ):
        from kanon.dburl import similar_names as _similar

        SETUP_MISSING.append("database")
        SETUP_DB_SIMILAR = _similar(os.environ)  # только имена переменных, без значений
    if not os.environ.get("KANON_SECRET_KEY"):
        SETUP_MISSING.append("KANON_SECRET_KEY")
    if os.environ.get("KANON_DEMO_SITE") != "1":
        SETUP_MISSING.append("KANON_DEMO_SITE")
    elif len(os.environ.get("KANON_DEMO_PASSWORD", "")) < 12:
        SETUP_MISSING.append("KANON_DEMO_PASSWORD")
SECRET_KEY = os.environ.get("KANON_SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY and SETUP_MISSING:
    import secrets as _secrets

    SECRET_KEY = _secrets.token_urlsafe(50)  # временный: сайт всё равно показывает только «Настройка не завершена»
if not SECRET_KEY:
    raise RuntimeError("Задайте KANON_SECRET_KEY (или KANON_DEBUG=1 для разработки).")

ALLOWED_HOSTS = [h for h in os.environ.get("KANON_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("KANON_CSRF_ORIGINS", "").split(",") if o]
# Vercel (демо-версия): Vercel сам задаёт VERCEL=1; адреса проекта — *.vercel.app.
if ON_VERCEL:
    ALLOWED_HOSTS.append(".vercel.app")
    CSRF_TRUSTED_ORIGINS.append("https://*.vercel.app")
# Демо-сайт: плашка «демо» на каждой странице и демо-входы (KANON_DEMO_PASSWORD) без режима отладки.
KANON_DEMO_SITE = os.environ.get("KANON_DEMO_SITE", "0") == "1"
# Адрес для ссылок и QR-кодов студентам, например https://qanun.tajmedun.tj (без «/» в конце).
KANON_PUBLIC_URL = os.environ.get("KANON_PUBLIC_URL", "").rstrip("/")
# За прокси (Codespaces, nginx) брать настоящий адрес из X-Forwarded-Host.
USE_X_FORWARDED_HOST = os.environ.get("KANON_USE_X_FORWARDED_HOST", "0") == "1"
if DEBUG:
    from kanon.codespaces import settings_from_env

    _cs = settings_from_env(os.environ)
    if _cs:  # показ в GitHub Codespaces: адрес …app.github.dev доверенный даже в старом Codespace
        ALLOWED_HOSTS += [h for h in _cs[0] if h not in ALLOWED_HOSTS]
        CSRF_TRUSTED_ORIGINS += [o for o in _cs[1] if o not in CSRF_TRUSTED_ORIGINS]
        USE_X_FORWARDED_HOST = USE_X_FORWARDED_HOST or _cs[2]
if USE_X_FORWARDED_HOST:
    # Тот же доверенный прокси сообщает и протокол — ссылки в QR будут https.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "org",
    "accounts",
    "norms",
    "portfolio",
    "instruments",
    "inspections",
    "capa",
    "feedback",
    "dashboard",
    "accreditation",
    "processes",
    "exams",
    "management",
    "residency",
]

MIDDLEWARE = [
    "core.middleware.setup_required",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.content_security_policy",
]

ROOT_URLCONF = "kanon.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context.roles",
                "core.nav.nav",
            ],
        },
    },
]

WSGI_APPLICATION = "kanon.wsgi.application"


def _database():
    # Боевой сервер: KANON_DATABASE_URL=postgres://пользователь:пароль@хост:5432/база
    # Vercel + Neon: база подключается кнопкой, адрес приходит в DATABASE_URL (с ?sslmode=require).
    from kanon.dburl import find

    url = find(os.environ)
    if not url:
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    from urllib.parse import parse_qsl

    u = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": u.path.lstrip("/"),
        "USER": u.username or "",
        "PASSWORD": u.password or "",
        "HOST": u.hostname or "",
        "PORT": str(u.port or 5432),
        # Параметры из адреса (sslmode=require, channel_binding…) — как их даёт поставщик базы.
        "OPTIONS": dict(parse_qsl(u.query)),
    }


DATABASES = {"default": _database()}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    # ASVS 2.1.1: не короче 12 символов и не похож на имя или email (аудит 16.10.2026).
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
import sys

if sys.argv[1:2] == ["test"]:
    # Только для тестов: быстрое хеширование паролей, на сервере не действует.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

CSRF_FAILURE_VIEW = "core.views.csrf_failure"
# ASVS 3.3.2: сессия живёт рабочий день, а не две недели.
SESSION_COOKIE_AGE = int(os.environ.get("KANON_SESSION_HOURS", "8")) * 3600
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "ru"
LANGUAGES = [("ru", "Русский"), ("tg", "Тоҷикӣ")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Dushanbe"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
# На Vercel диск только для чтения, кроме /tmp: файлы демо-версии живут там временно (это сказано на плашке «демо»).
MEDIA_ROOT = Path(os.environ.get("KANON_MEDIA_ROOT") or ("/tmp/kanon-media" if ON_VERCEL else BASE_DIR / "media"))
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG and os.environ.get("KANON_HTTPS", "1") == "1":
    # Рабочий сервер за nginx с HTTPS (deploy/nginx-kanon.conf): nginx сам ставит X-Forwarded-Proto.
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # HSTS: начинаем с одного дня; увеличить (KANON_HSTS_SECONDS=31536000), когда HTTPS проверен.
    SECURE_HSTS_SECONDS = int(os.environ.get("KANON_HSTS_SECONDS", "86400"))
    # HSTS только для адреса «Канона»: на поддомены и в список preload — нет, это навязало бы HTTPS
    # всему сайту университета (tajmedun.tj и его поддоменам), а это не наше решение.
    SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
