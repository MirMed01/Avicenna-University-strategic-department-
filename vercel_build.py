"""Сборка демо-версии на Vercel: таблицы базы, данные ТГМУ, демо-входы, оформление.

Запускается Vercel при каждой сборке (vercel.json → buildCommand). Повторный запуск безопасен:
загрузка данных не дублирует и не затирает записи. Настройка — docs/VERCEL.md.
"""

import os
import subprocess
import sys


def run(*args):
    print("→", " ".join(args), flush=True)
    subprocess.run([sys.executable, "manage.py", *args], check=True)


def main():
    if not (os.environ.get("DATABASE_URL") or os.environ.get("KANON_DATABASE_URL")):
        sys.exit("Нет базы данных: подключите в Vercel базу Neon (Storage → Neon) — появится DATABASE_URL. См. docs/VERCEL.md.")
    if not os.environ.get("KANON_SECRET_KEY"):
        sys.exit("Нет KANON_SECRET_KEY: задайте его в Vercel → Settings → Environment Variables. См. docs/VERCEL.md.")
    run("migrate", "--noinput")
    run("load_initial_data")
    if os.environ.get("KANON_DEMO_SITE") == "1":
        run("setup_demo")
    run("collectstatic", "--noinput")


if __name__ == "__main__":
    main()
