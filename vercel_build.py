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
    from kanon.dburl import find, similar_names

    if not find(os.environ):
        seen = ", ".join(similar_names(os.environ)) or "нет"
        sys.exit("Нет базы данных: подключите в Vercel базу Neon (Storage → Create Database → Neon → Connect) "
                 f"и нажмите Redeploy. Похожие переменные, которые видит сборка: {seen}. См. docs/VERCEL.md.")
    if not os.environ.get("KANON_SECRET_KEY"):
        sys.exit("Нет KANON_SECRET_KEY: задайте его в Vercel → Settings → Environment Variables. См. docs/VERCEL.md.")
    print("База данных найдена.", flush=True)
    run("migrate", "--noinput")
    run("load_initial_data")
    if os.environ.get("KANON_DEMO_SITE") == "1":
        run("setup_demo")
    run("collectstatic", "--noinput")


if __name__ == "__main__":
    main()
