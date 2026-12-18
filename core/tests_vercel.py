"""Демо-версия на Vercel: адреса *.vercel.app, база Neon через DATABASE_URL, демо-входы только с заданным паролем."""

import json
import os
import subprocess
import sys

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings


def settings_under(env):
    """Значения настроек при заданных переменных окружения (как их увидит программа на Vercel)."""
    code = ("import json, django.conf as c; from kanon import settings as s; "
            "print(json.dumps({'hosts': s.ALLOWED_HOSTS, 'origins': s.CSRF_TRUSTED_ORIGINS, 'db': s.DATABASES['default'], "
            "'media': str(s.MEDIA_ROOT), 'demo': s.KANON_DEMO_SITE, 'ssl': getattr(s, 'SECURE_SSL_REDIRECT', False)}, default=str))")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("KANON_", "VERCEL", "DATABASE_URL", "CODESPACES"))}
    out = subprocess.run([sys.executable, "-c", code], env={**clean, **env}, cwd=settings.BASE_DIR, capture_output=True,
                         text=True, check=True)
    return json.loads(out.stdout)


class VercelSettingsTests(TestCase):
    def test_vercel_hosts_neon_database_and_tmp_media(self):
        s = settings_under({"VERCEL": "1", "KANON_SECRET_KEY": "x" * 50, "KANON_DEMO_SITE": "1",
                            "DATABASE_URL": "postgres://u:p@ep-demo.neon.tech/neondb?sslmode=require&channel_binding=require"})
        self.assertIn(".vercel.app", s["hosts"])
        self.assertIn("https://*.vercel.app", s["origins"])
        self.assertEqual((s["db"]["HOST"], s["db"]["NAME"]), ("ep-demo.neon.tech", "neondb"))
        self.assertEqual(s["db"]["OPTIONS"], {"sslmode": "require", "channel_binding": "require"})
        self.assertEqual(s["media"], "/tmp/kanon-media")  # диск Vercel только для чтения, кроме /tmp
        self.assertTrue(s["demo"] and s["ssl"])

    def test_university_server_unchanged(self):
        s = settings_under({"KANON_SECRET_KEY": "x" * 50, "KANON_DATABASE_URL": "postgres://u:p@db/kanon"})
        self.assertNotIn(".vercel.app", s["hosts"])
        self.assertEqual(s["db"]["OPTIONS"], {})
        self.assertFalse(s["demo"])


class DemoSiteTests(TestCase):
    def setUp(self):
        call_command("load_initial_data", stdout=open(os.devnull, "w"))

    @override_settings(DEBUG=False, KANON_DEMO_SITE=True)
    def test_demo_site_requires_owner_password(self):
        os.environ.pop("KANON_DEMO_PASSWORD", None)
        with self.assertRaises(CommandError):
            call_command("setup_demo", stdout=open(os.devnull, "w"))
        os.environ["KANON_DEMO_PASSWORD"] = "Demo-Qanun-2026!"
        self.addCleanup(os.environ.pop, "KANON_DEMO_PASSWORD", None)
        from io import StringIO

        out = StringIO()
        call_command("setup_demo", stdout=out)
        self.assertNotIn("Demo-Qanun-2026!", out.getvalue())  # пароль не попадает в журнал сборки Vercel
        self.assertTrue(self.client.login(email="director@demo.local", password="Demo-Qanun-2026!"))

    @override_settings(DEBUG=False, KANON_DEMO_SITE=False)
    def test_real_server_never_creates_demo_users(self):
        with self.assertRaises(CommandError):
            call_command("setup_demo", stdout=open(os.devnull, "w"))

    @override_settings(KANON_DEMO_SITE=True)
    def test_no_demo_banner(self):
        # Владелец попросил убрать плашку «Демо-версия» со страниц.
        self.assertNotContains(self.client.get("/login/"), "Демо-версия «Канона».")


class DatabaseUrlNamesTests(TestCase):
    """Vercel может назвать адрес базы по-разному (в том числе с приставкой) — программа находит любой."""

    def test_names(self):
        from kanon.dburl import find, similar_names

        self.assertEqual(find({"POSTGRES_URL": "postgres://a"}), "postgres://a")
        self.assertEqual(find({"STORAGE_DATABASE_URL": "postgresql://b", "PGHOST": "x"}), "postgresql://b")
        self.assertEqual(find({"KANON_DATABASE_URL": "postgres://own", "DATABASE_URL": "postgres://neon"}), "postgres://own")
        self.assertEqual(find({"SOME_DATABASE_URL": "not-a-url"}), "")
        self.assertEqual(similar_names({"PGHOST": "x", "HOME": "/"}), ["PGHOST"])


class SetupMissingPageTests(TestCase):
    """Vercel: если в настройках проекта чего-то не хватает, сайт показывает список вместо ошибки сборки."""

    @override_settings(SETUP_MISSING=["database", "KANON_SECRET_KEY"], SETUP_DB_SIMILAR=["PGHOST"], SETUP_ENV="production",
                       SETUP_KANON_NAMES=["'KANON_SECRET_KEY '"])
    def test_page_lists_what_is_missing(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 503)
        self.assertContains(r, 'data-missing="database"', status_code=503)
        self.assertContains(r, 'data-missing="KANON_SECRET_KEY"', status_code=503)
        self.assertContains(r, "PGHOST", status_code=503)
        self.assertContains(r, "production", status_code=503)  # окружение и имена с опечаткой (пробел) видны
        self.assertContains(r, "KANON_SECRET_KEY ", status_code=503)
        self.assertNotContains(r, 'data-missing="KANON_DEMO_PASSWORD"', status_code=503)

    def test_nothing_missing_means_normal_site(self):
        self.assertEqual(self.client.get("/login/").status_code, 200)

    def test_build_does_not_fail_without_settings(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("KANON_", "DATABASE_URL", "POSTGRES"))}
        r = subprocess.run([sys.executable, "vercel_build.py"], env={**env, "VERCEL": "1"}, cwd=settings.BASE_DIR,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("Настройка не завершена", r.stdout)

    def _build(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("KANON_", "DATABASE_URL", "POSTGRES"))}
        env.update(VERCEL="1", KANON_SECRET_KEY="k" * 60, KANON_DEMO_SITE="1",
                   DATABASE_URL="postgresql://u:p@127.0.0.1:1/none?connect_timeout=3", **extra)
        return subprocess.run([sys.executable, "vercel_build.py"], env=env, cwd=settings.BASE_DIR, capture_output=True, text=True)

    def test_build_short_demo_password_is_listed_not_crash(self):
        # Сборка на Vercel упала с кодом 1 после добавления переменных: короткий пароль ронял setup_demo в конце сборки.
        r = self._build(KANON_DEMO_PASSWORD="short")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("KANON_DEMO_PASSWORD", r.stdout)
        self.assertIn("12", r.stdout)

    def test_build_failure_names_the_step(self):
        # Когда сборка всё же падает, в журнале — понятная строка: на каком шаге и что сделать.
        r = self._build(KANON_DEMO_PASSWORD="long-enough-password")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Сборка остановлена на шаге «migrate»", r.stdout)
