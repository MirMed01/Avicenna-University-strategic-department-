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

    missing = []
    if not find(os.environ):
        missing.append("база данных (похожие переменные: " + (", ".join(similar_names(os.environ)) or "нет") + ")")
    for name in ("KANON_SECRET_KEY", "KANON_DEMO_SITE", "KANON_DEMO_PASSWORD"):
        if not os.environ.get(name):
            missing.append(name)
    if missing:
        # Сборку не обрываем: сайт покажет страницу «Настройка не завершена» со списком — так причину видно по адресу сайта.
        print("Настройка не завершена, не хватает: " + "; ".join(missing) + ". См. docs/VERCEL.md.", flush=True)
        run("collectstatic", "--noinput")
        return
    print("База данных найдена.", flush=True)
    run("migrate", "--noinput")
    run("load_initial_data")
    if os.environ.get("KANON_DEMO_SITE") == "1":
        run("setup_demo")
    run("collectstatic", "--noinput")


if __name__ == "__main__":
    main()
