"""Сборка демо-версии на Vercel: таблицы базы, данные ТГМУ, демо-входы, оформление.

Запускается Vercel при каждой сборке (vercel.json → buildCommand). Повторный запуск безопасен:
загрузка данных не дублирует и не затирает записи. Настройка — docs/VERCEL.md.
"""

import os
import subprocess
import sys
import time

HINTS = {
    "migrate": "база не отвечает или отказала во входе — проверьте подключение Neon (Storage) и сделайте Redeploy",
    "load_initial_data": "ошибка при загрузке данных ТГМУ — пришлите строки журнала выше этой",
    "setup_demo": "ошибка при создании демо-входов — пришлите строки журнала выше этой",
}


def run(*args):
    print("→", " ".join(args), flush=True)
    start = time.time()
    if subprocess.run([sys.executable, "manage.py", *args]).returncode:
        # Волна Vercel: Vercel пишет только «exited with 1» — называем шаг, чтобы причину было видно в журнале сборки.
        print(f"Сборка остановлена на шаге «{args[0]}»: " + HINTS.get(args[0], "см. строки выше") + ".", flush=True)
        sys.exit(1)
    print(f"  готово за {time.time() - start:.0f} с", flush=True)


def main():
    from kanon.dburl import find, similar_names

    missing = []
    if not find(os.environ):
        missing.append("база данных (похожие переменные: " + (", ".join(similar_names(os.environ)) or "нет") + ")")
    for name in ("KANON_SECRET_KEY", "KANON_DEMO_SITE", "KANON_DEMO_PASSWORD"):
        if not os.environ.get(name):
            missing.append(name)
    if 0 < len(os.environ.get("KANON_DEMO_PASSWORD", "")) < 12:
        # Короткий пароль раньше ронял setup_demo в самом конце сборки (Vercel: «exited with 1»).
        missing.append("KANON_DEMO_PASSWORD — не короче 12 символов")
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
