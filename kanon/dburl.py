"""Где взять адрес базы данных. Одно место — для настроек и для сборки на Vercel.

Свой сервер: KANON_DATABASE_URL. Vercel + Neon: при подключении базы Vercel называет переменную DATABASE_URL,
POSTGRES_URL или с приставкой, выбранной при подключении (например, STORAGE_DATABASE_URL) — подходят все.
"""

NAMES = ("KANON_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL")


def find(env):
    for name in NAMES:
        if env.get(name):
            return env[name]
    for name in sorted(env):  # приставка, выбранная при подключении базы в Vercel
        if name.endswith(("_DATABASE_URL", "_POSTGRES_URL")) and env[name].startswith(("postgres://", "postgresql://")):
            return env[name]
    return ""


def similar_names(env):
    """Имена переменных, похожих на адрес базы, — для понятной ошибки сборки (значения не показываем)."""
    return sorted(n for n in env if any(w in n for w in ("DATABASE", "POSTGRES", "PG", "NEON")))
