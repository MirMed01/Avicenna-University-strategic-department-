from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from accounts.models import User


class DemoSetupTests(TestCase):
    @override_settings(DEBUG=True)
    def test_demo_users_created_and_can_log_in(self):
        call_command("load_initial_data", stdout=StringIO())
        out = StringIO()
        with self.settings(BASE_DIR=self._tmp()):
            call_command("setup_demo", stdout=out)
        password = out.getvalue().strip().rsplit("Пароль: ", 1)[1]
        self.assertEqual(User.objects.filter(email__endswith="@demo.local").count(), 6)
        self.assertTrue(self.client.login(email="teacher@demo.local", password=password))
        teacher = User.objects.get(email="teacher@demo.local")
        self.assertEqual(teacher.roles.get().org_unit.kind, "department")
        # Пробный экзамен — по учебному банку заданий (4 направления, с источниками), без вымышленных текстов.
        from residency.models import Cycle

        trial = Cycle.objects.get(title="Пробный экзамен IMCA", is_demo=True)
        # Банк Центра: по 3 параллельных билета на направление, коды распределены по разным билетам.
        self.assertEqual(sorted(set(trial.keys.values_list("direction", flat=True))), ["obgyn", "pediatrics", "surgery", "therapy"])
        self.assertEqual(sorted(set(trial.keys.values_list("number", flat=True))), [1, 2, 3])
        self.assertGreater(len(set(trial.passes.values_list("ticket", flat=True))), 1)
        self.assertTrue(all(it["source"] for k in trial.keys.all() for it in k.items))
        self.assertFalse(Cycle.objects.filter(title="Экзамен в системе (демо)").exists())
        self.assertTrue(trial.passes.filter(resident__direction="obgyn").exists())
        # Владелец 21.12.2026: надписи «демо» в программе нет — ни в названиях, ни в именах.
        from feedback.models import Campaign
        from residency.models import Resident

        self.assertFalse(Cycle.objects.filter(title__icontains="демо").exists())
        self.assertFalse(Resident.objects.filter(full_name__icontains="демо").exists())
        self.assertFalse(User.objects.filter(full_name__icontains="демо").exists())
        self.assertFalse(Campaign.objects.filter(title__icontains="демо").exists())
        self.assertEqual(Cycle.objects.filter(is_demo=True).count(), 3)

    @override_settings(DEBUG=True)
    def test_old_demo_labels_removed_on_rerun(self):
        # Сайт, собранный раньше: записи с «(демо)» переименовываются, а не дублируются.
        call_command("load_initial_data", stdout=StringIO())
        with self.settings(BASE_DIR=self._tmp()):
            call_command("setup_demo", stdout=StringIO())
        from residency.models import Cycle, Resident

        Cycle.objects.filter(title="Пилотный цикл IMCA").update(title="Пилотный цикл IMCA (демо)", is_demo=False)
        Resident.objects.filter(code="DEMO-R01").update(full_name="Ординатор 01 (демо)")
        User.objects.filter(email="rector@demo.local").update(full_name="Ректор (демо)")
        with self.settings(BASE_DIR=self._tmp()):
            call_command("setup_demo", stdout=StringIO())
        self.assertEqual(Cycle.objects.filter(title__startswith="Пилотный цикл IMCA").count(), 1)
        self.assertTrue(Cycle.objects.get(title="Пилотный цикл IMCA").is_demo)
        self.assertEqual(Resident.objects.get(code="DEMO-R01").full_name, "Ординатор 01")
        self.assertEqual(User.objects.get(email="rector@demo.local").full_name, "Ректор")

    @override_settings(DEBUG=False)
    def test_demo_refused_outside_debug(self):
        with self.assertRaises(CommandError):
            call_command("setup_demo", stdout=StringIO())

    def _tmp(self):
        import tempfile
        from pathlib import Path

        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d


class CodespacesLoginTests(TestCase):
    """Codespaces пересылает запрос с Host и Origin = localhost:8000 (https). Вход не должен падать с 403."""

    def test_login_through_codespaces_proxy(self):
        import json

        from django.conf import settings

        env = json.loads((settings.BASE_DIR / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))["containerEnv"]
        origins = env["KANON_CSRF_ORIGINS"].split(",")
        User.objects.create_user("d@demo.local", "Demo-pass-2026", full_name="Д", is_active=True)
        with self.settings(CSRF_TRUSTED_ORIGINS=origins, ALLOWED_HOSTS=["localhost", ".app.github.dev"]):
            c = self.client_class(enforce_csrf_checks=True)
            page = c.get("/login/", HTTP_HOST="localhost:8000")
            token = page.cookies["csrftoken"].value
            r = c.post("/login/", {"username": "d@demo.local", "password": "Demo-pass-2026", "csrfmiddlewaretoken": token},
                       HTTP_HOST="localhost:8000", HTTP_ORIGIN="https://localhost:8000")
        self.assertEqual(r.status_code, 302)


class CodespacesForwardedTests(TestCase):
    """За прокси Codespaces: вход не ломается, а ссылки для студентов ведут на внешний адрес https."""

    def setUp(self):
        import json

        from django.conf import settings

        env = json.loads((settings.BASE_DIR / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))["containerEnv"]
        self.assertEqual(env["KANON_USE_X_FORWARDED_HOST"], "1")
        self.over = self.settings(CSRF_TRUSTED_ORIGINS=env["KANON_CSRF_ORIGINS"].split(","), ALLOWED_HOSTS=["localhost", ".app.github.dev"],
                                  USE_X_FORWARDED_HOST=True, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
        self.over.enable()
        self.addCleanup(self.over.disable)
        self.h = {"HTTP_HOST": "localhost:8000", "HTTP_X_FORWARDED_HOST": "demo-8000.app.github.dev", "HTTP_X_FORWARDED_PROTO": "https"}

    def test_login_and_student_links(self):
        from datetime import date

        from accounts.models import Role, RoleAssignment
        from feedback.models import Campaign
        from instruments.models import Instrument, InstrumentVersion, Item, Section
        from org.models import OrgUnit

        uni = OrgUnit.objects.create(kind="university", name="ТГМУ")
        dep = OrgUnit.objects.create(kind="department", name="К", parent=uni)
        u = User.objects.create_user("d@demo.local", "Demo-pass-2026", full_name="Д", is_active=True)
        RoleAssignment.objects.create(user=u, role=Role.DIRECTOR, org_unit=uni)
        c = self.client_class(enforce_csrf_checks=True)
        token = c.get("/login/", **self.h).cookies["csrftoken"].value
        r = c.post("/login/", {"username": "d@demo.local", "password": "Demo-pass-2026", "csrfmiddlewaretoken": token},
                   HTTP_ORIGIN="https://localhost:8000", **self.h)
        self.assertEqual(r.status_code, 302)
        inst = Instrument.objects.create(code="s", title="А", kind="survey", respondent="student")
        v = InstrumentVersion.objects.create(instrument=inst)
        Item.objects.create(section=Section.objects.create(version=v, title="Р"), code="a", text="?", type="scale")
        v.publish()
        camp = Campaign.objects.create(title="О", version=v, org_unit=dep, closes_on=date(2099, 1, 1))
        camp.add_codes(1)
        page = c.get(f"/feedback/{camp.pk}/codes/", **self.h)
        self.assertContains(page, "https://demo-8000.app.github.dev/s/")


class CsrfFailureTests(TestCase):
    """Дефект, который увидел владелец: устаревшая форма давала английскую техническую страницу 403."""

    def test_stale_form_shows_clear_message(self):
        u = User.objects.create_user("x@demo.local", "Demo-pass-2026", full_name="Х", is_active=True)
        c = self.client_class(enforce_csrf_checks=True)
        c.force_login(u)
        c.get("/")
        r = c.post("/accounts/profile/", {"full_name": "Y", "csrfmiddlewaretoken": "устаревший-ключ" * 2})
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "Страница устарела", status_code=403)
        self.assertNotContains(r, "CSRF", status_code=403)


@override_settings(DEBUG=True)
class TajikSmokeTests(TestCase):
    """Все основные страницы открываются на таджикском; выгрузки работают; ключевые надписи переведены."""

    @classmethod
    def setUpTestData(cls):
        import tempfile
        from pathlib import Path

        call_command("load_initial_data", stdout=StringIO())
        with override_settings(BASE_DIR=Path(tempfile.mkdtemp())):
            call_command("setup_demo", stdout=StringIO())

    def tg(self, email):
        self.client.force_login(User.objects.get(email=email))
        self.client.post("/i18n/setlang/", {"language": "tg", "next": "/"})

    def test_pages_render_in_tajik(self):
        from accreditation.models import Cycle
        from capa.models import Problem
        from feedback.models import Campaign
        from inspections.models import Inspection
        from instruments.models import Instrument
        from org.models import OrgUnit

        self.tg("director@demo.local")
        insp = Inspection.objects.first()
        urls = ["/", "/dashboard/", "/structure/", f"/structure/{OrgUnit.objects.filter(kind='department').first().pk}/",
                "/norms/", "/instruments/", f"/instruments/{Instrument.objects.first().current_version().pk}/",
                f"/instruments/{Instrument.objects.first().current_version().pk}/try/",
                "/inspections/", f"/inspections/{insp.pk}/", f"/inspections/tasks/{insp.tasks.first().pk}/",
                "/plans/", "/plans/problems/", "/feedback/", f"/feedback/{Campaign.objects.first().pk}/",
                f"/feedback/{Campaign.objects.first().pk}/codes/", "/accreditation/", f"/accreditation/{Cycle.objects.first().pk}/",
                "/portfolio/", "/portfolio/new/", "/accounts/users/", "/journal/", "/inspections/new/", "/feedback/new/"]
        for url in urls:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
        home = self.client.get("/").content.decode()
        for ru, tg in (("Структура", "Сохтор"), ("Проверки", "Санҷишҳо")):
            self.assertIn(tg, home)
        self.assertIn('lang="tg"', home)

    def test_exports_in_tajik(self):
        from io import BytesIO

        from openpyxl import load_workbook

        from accreditation.models import Cycle

        self.tg("rector@demo.local")
        x = self.client.get("/dashboard/export.xlsx")
        self.assertEqual(x.status_code, 200)
        names = load_workbook(BytesIO(x.content)).sheetnames
        self.assertTrue(all(len(n) <= 31 for n in names))
        self.assertNotIn("Тепловая карта", names)
        self.assertEqual(self.client.get("/dashboard/report.docx").status_code, 200)
        self.assertEqual(self.client.get(f"/accreditation/{Cycle.objects.first().pk}/report.docx").status_code, 200)

    def test_student_page_in_tajik(self):
        from feedback.models import AccessCode

        code = AccessCode.objects.filter(used=False, campaign__is_open=True).first().code  # открытый демо-опрос
        self.client.post("/i18n/setlang/", {"language": "tg", "next": "/"})
        r = self.client.get(f"/s/{code}/")
        self.assertContains(r, "Машғулиятҳои кафедра")
        self.assertNotContains(r, "Отправить анонимно")


class SeedFitsDatabaseTests(TestCase):
    """Дефект, найденный на PostgreSQL: ссылка IAAR длиннее 200 символов. SQLite длину не проверяет — проверяем сами."""

    def test_all_seed_values_fit_field_lengths(self):
        from django.apps import apps

        call_command("load_initial_data", stdout=StringIO())
        too_long = []
        for model in apps.get_models():
            for f in model._meta.concrete_fields:
                if getattr(f, "max_length", None) and f.get_internal_type() in ("CharField", "URLField", "SlugField", "EmailField", "FileField"):
                    for pk, v in model.objects.values_list("pk", f.attname):
                        if v and len(str(v)) > f.max_length:
                            too_long.append(f"{model.__name__}.{f.name} #{pk}: {len(str(v))} > {f.max_length}")
        self.assertEqual(too_long, [])


class HealthTests(TestCase):
    def test_health_without_login(self):
        r = self.client.get("/health/")
        self.assertEqual((r.status_code, r.content), (200, b"ok"))


class NoMedicalWordsTests(TestCase):
    """Владелец: «поставить диагноз кафедре не можем» — в интерфейсе только термины менеджмента качества."""

    WORDS = ("диагноз", "находк", "лечени", "здоровь", "паутинк", "обследован", "болезн", "помогло",
             "лёгкое отклонение", "выраженное отклонение",
             "ташхис", "бозёфт", "табобат", "муоина", "тортанак")  # таджикские соответствия

    def test_interface_texts_have_no_medical_words(self):
        import re
        from pathlib import Path

        from django.conf import settings

        base = Path(settings.BASE_DIR)
        texts = {str(p): p.read_text() for p in (base / "templates").rglob("*.html")}
        # Строки перевода (без комментариев и устаревших «#~»): и русский оригинал, и таджикский текст.
        # Исключение — названия разделов экзамена ординаторов IMCA (residency/): там клинические термины — сам предмет
        # оценки по Концепции IMCA (диагностика, лечение), а не язык системы качества о кафедрах.
        for entry in (base / "locale/tg/LC_MESSAGES/django.po").read_text().split("\n\n"):
            refs = [r for line in entry.splitlines() if line.startswith("#:") for r in line[2:].split()]
            if refs and all(r.startswith("residency/") for r in refs):
                continue
            texts.update({f"django.po: {line[:60]}": line for line in entry.splitlines() if line and not line.startswith("#")})
        pattern = re.compile("|".join(self.WORDS), re.IGNORECASE)
        bad = [name for name, text in texts.items() if pattern.search(text.replace("Корҳои табобатӣ", ""))]
        self.assertEqual(bad, [])


class SettingsPageTests(TestCase):
    """Гибкость: Центр сам меняет пороги и правила; каждое изменение — в журнал."""

    def setUp(self):
        from accounts.models import Role, RoleAssignment
        from org.models import OrgUnit

        uni = OrgUnit.objects.create(kind="university", name="ТГМУ")
        self.director = User.objects.create_user("d@x.tj", "pass12345!", full_name="Директор")
        RoleAssignment.objects.create(user=self.director, role=Role.DIRECTOR, org_unit=uni)
        self.teacher = User.objects.create_user("t@x.tj", "pass12345!", full_name="Преподаватель")
        RoleAssignment.objects.create(user=self.teacher, role=Role.TEACHER, org_unit=uni)

    def form_data(self, **changes):
        from core import config

        data = {k: str(v) for k, v in config.get_many().items()}
        data.update({k: str(v) for k, v in changes.items()})
        return data

    def test_director_changes_setting_and_it_is_logged(self):
        from core import config
        from core.models import AuditLog

        self.assertEqual(config.get("feedback_min_respondents"), 5)
        self.client.force_login(self.director)
        r = self.client.post("/settings/", self.form_data(feedback_min_respondents=7))
        self.assertRedirects(r, "/settings/")
        self.assertEqual(config.get("feedback_min_respondents"), 7)
        self.assertTrue(AuditLog.objects.filter(description__contains="было 5, стало 7").exists())

    def test_value_below_minimum_rejected(self):
        from core import config

        self.client.force_login(self.director)
        r = self.client.post("/settings/", self.form_data(feedback_min_respondents=2))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(config.get("feedback_min_respondents"), 5)

    def test_teacher_has_no_access(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get("/settings/").status_code, 403)


class SeedRegistryTests(TestCase):
    def test_classifier_and_processes_loaded_and_rerun_safe(self):
        from capa.models import Problem, ProblemGroup
        from processes.models import Process

        call_command("load_initial_data", stdout=StringIO())
        self.assertEqual(ProblemGroup.objects.count(), 10)
        self.assertGreaterEqual(Problem.objects.count(), 49)
        self.assertEqual(Problem.objects.get(code="П-01").group.code, "6")
        p = Process.objects.get(code="О-4")
        self.assertTrue(p.norm_nodes.filter(version__framework__code="iaar-bmifo", code="3").exists())
        self.assertTrue(p.indicators.filter(code="ГО-3").exists())
        # Правка Центра не затирается повторной загрузкой
        Process.objects.filter(code="О-4").update(title="Оценивание (правка Центра)")
        call_command("load_initial_data", stdout=StringIO())
        self.assertEqual(Process.objects.get(code="О-4").title, "Оценивание (правка Центра)")
        self.assertEqual(Process.objects.count(), 55)
        # Типовые карты: кафедра — 10 процессов и 15 подпроцессов, факультет — 6 и 7; у каждого есть инструмент оценки.
        dep = Process.objects.filter(level="department")
        self.assertEqual((dep.filter(parent__isnull=True).count(), dep.filter(parent__isnull=False).count()), (10, 15))
        self.assertEqual(Process.objects.filter(level="faculty").count(), 13)
        self.assertFalse(Process.objects.filter(level__in=["department", "faculty"], instruments__isnull=True).exists())
        self.assertEqual(Process.objects.get(code="К-3.2").parent.code, "К-3")
        self.assertTrue(Process.objects.get(code="К-1.2").instruments.filter(code="syllabus-review").exists())
        from processes.models import strategy_shares

        self.assertEqual(strategy_shares()[2], 17)  # Стратегия 4.2/4.3 — только процессы университета


class OldCodespaceLoginTests(TestCase):
    """Дефект 16.10.2026: в Codespace со старыми настройками любой пароль давал «Страница устарела» (Origin не доверен)."""

    H = {"HTTP_HOST": "localhost:8000", "HTTP_X_FORWARDED_HOST": "animated-enigma-8000.app.github.dev",
         "HTTP_X_FORWARDED_PROTO": "https", "HTTP_ORIGIN": "https://animated-enigma-8000.app.github.dev"}

    def login(self, **settings):
        User.objects.create_user("d@demo.local", "Demo-pass-2026", full_name="Д", is_active=True)
        with self.settings(**settings):
            c = self.client_class(enforce_csrf_checks=True)
            token = c.get("/login/", **self.H).cookies["csrftoken"].value
            return c.post("/login/", {"username": "d@demo.local", "password": "Demo-pass-2026", "csrfmiddlewaretoken": token}, **self.H)

    def test_old_settings_reproduce_the_defect(self):
        r = self.login(CSRF_TRUSTED_ORIGINS=["https://localhost:8000"], ALLOWED_HOSTS=["localhost", ".app.github.dev"], DEBUG=True)
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "Origin checking failed", status_code=403)  # в режиме показа причина видна

    def test_codespace_detected_from_github_variables(self):
        from kanon.codespaces import settings_from_env

        self.assertIsNone(settings_from_env({}))
        hosts, origins, forwarded = settings_from_env(
            {"CODESPACES": "true", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"})
        r = self.login(CSRF_TRUSTED_ORIGINS=["https://localhost:8000"] + origins, ALLOWED_HOSTS=["localhost"] + hosts,
                       USE_X_FORWARDED_HOST=forwarded, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(r.status_code, 302)


class CodespaceHttpOriginTests(TestCase):
    """Дефект 16.10.2026 (снимок владельца): Codespaces прислал форму с Origin http://localhost:8000 — «Origin checking failed»."""

    def test_login_with_http_localhost_origin(self):
        from kanon.codespaces import settings_from_env

        hosts, origins, forwarded = settings_from_env({"CODESPACES": "true"})
        User.objects.create_user("d@demo.local", "Demo-pass-2026", full_name="Д", is_active=True)
        h = {"HTTP_HOST": "localhost:8000", "HTTP_X_FORWARDED_HOST": "animated-enigma-8000.app.github.dev",
             "HTTP_X_FORWARDED_PROTO": "https", "HTTP_ORIGIN": "http://localhost:8000"}
        with self.settings(CSRF_TRUSTED_ORIGINS=origins, ALLOWED_HOSTS=["localhost"] + hosts, USE_X_FORWARDED_HOST=forwarded,
                           SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")):
            c = self.client_class(enforce_csrf_checks=True)
            token = c.get("/login/", **h).cookies["csrftoken"].value
            r = c.post("/login/", {"username": "d@demo.local", "password": "Demo-pass-2026", "csrfmiddlewaretoken": token}, **h)
        self.assertEqual(r.status_code, 302)


class NavigationTests(TestCase):
    """Меню в стиле iOS: разделы по группам, подсветка текущего, пункты по правам; нижние вкладки на телефоне."""

    def setUp(self):
        from accounts.models import Role, RoleAssignment
        from org.models import OrgUnit

        uni = OrgUnit.objects.create(kind="university", name="ТГМУ")
        self.director = User.objects.create_user("d@x.tj", "pass12345!", full_name="Директор")
        RoleAssignment.objects.create(user=self.director, role=Role.DIRECTOR, org_unit=uni)
        self.teacher = User.objects.create_user("t@x.tj", "pass12345!", full_name="Преподаватель")
        RoleAssignment.objects.create(user=self.teacher, role=Role.TEACHER, org_unit=uni)

    def items(self, r):
        return {i["name"]: i for g in r.context["nav_groups"] for i in g["items"]}

    def test_active_section_and_rights(self):
        self.client.force_login(self.director)
        r = self.client.get("/processes/?level=department")
        items = self.items(r)
        self.assertTrue(items["processes:index"]["active"])
        self.assertFalse(items["home"]["active"])
        self.assertIn("settings", items)
        self.assertEqual([t["name"] for t in r.context["nav_tabs"]], ["home", "inspections:index", "capa:index", "processes:index"])
        self.assertContains(r, 'class="tabbar')
        self.client.force_login(self.teacher)
        items = self.items(self.client.get("/"))
        self.assertTrue(items["home"]["active"])
        self.assertNotIn("settings", items)
        self.assertNotIn("management:index", items)

    def test_section_outside_tabs_marks_menu(self):
        self.client.force_login(self.director)
        r = self.client.get("/settings/")
        self.assertTrue(r.context["nav_more_active"])


class AccessibilityTokensTests(TestCase):
    """WCAG 2.2 AA (п. 1.4.3): мелкий текст — контраст не ниже 4,5:1. Аудит 16.10.2026 нашёл 1364 нарушения в теме iOS."""

    def tokens(self, block):
        import re

        return {k: v.strip() for k, v in re.findall(r"--([\w-]+):\s*([^;]+);", block)}

    def themes(self):
        from pathlib import Path

        from django.conf import settings

        css = Path(settings.BASE_DIR, "static", "kanon.css").read_text(encoding="utf-8")
        light = self.tokens(css[css.index(":root{"):css.index("}", css.index(":root{"))])
        dark_start = css.index("@media (prefers-color-scheme:dark){:root{")
        dark = {**light, **self.tokens(css[dark_start:css.index("}}", dark_start)])}
        return {"светлая": light, "тёмная": dark}

    @staticmethod
    def rgba(value, under=(255, 255, 255)):
        import re

        if value.startswith("#"):
            h = value[1:]
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        r, g, b, a = [float(x) for x in re.findall(r"[\d.]+", value)]
        return tuple(round(c * a + u * (1 - a)) for c, u in zip((r, g, b), under))

    @staticmethod
    def contrast(fg, bg):
        def lum(c):
            c = [x / 255 for x in c]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        a, b = sorted((lum(fg), lum(bg)), reverse=True)
        return (a + 0.05) / (b + 0.05)

    def test_text_contrast_in_both_themes(self):
        for name, t in self.themes().items():
            paper, bg = self.rgba(t["paper"]), self.rgba(t["bg"])
            pairs = {"muted/paper": (t["muted"], paper), "muted/bg": (t["muted"], bg), "accent/paper": (t["accent"], paper),
                     "ghost": (t["accent-strong"], self.rgba(t["accent-soft"], bg)),
                     "ok": (t["ok"], self.rgba(t["ok-bg"], paper)), "warn": (t["warn"], self.rgba(t["warn-bg"], paper)),
                     "bad": (t["bad"], self.rgba(t["bad-bg"], paper)), "кнопка": (t["accent-ink"], self.rgba(t["accent"]))}
            for label, (fg, under) in pairs.items():
                with self.subTest(theme=name, pair=label):
                    self.assertGreaterEqual(self.contrast(self.rgba(fg, under), under), 4.5)

    def test_no_empty_table_headers(self):
        from pathlib import Path

        from django.conf import settings

        bad = [str(p) for p in Path(settings.BASE_DIR, "templates").rglob("*.html") if "<th></th>" in p.read_text(encoding="utf-8")]
        self.assertEqual(bad, [])
