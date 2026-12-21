"""Отчёт по программе ординатуры: независимая оценка качества подготовки по результатам IMCA —
разделы программы по циклам (динамика), порог из «Настроек», безопасность, надёжность теста, только группы."""

from datetime import date

from core.models import Setting
from residency.models import Cycle, Resident, Result, TicketKey
from residency.tests import ResidencyBase


def platform(sections, safety=80, critical=0):
    block = {"sba": [38, 50], "tasks": [13, 20], "kfq": [12.5, 20], "case": [4, 6], "safety": safety, "critical": critical}
    return {"b1": dict(block), "b2": dict(block), "sections": sections}


class ProgramReportTests(ResidencyBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.later = Cycle.objects.create(title="Второй цикл", exam_date=date(2028, 3, 1))
        therapy = list(Resident.objects.filter(direction="therapy").order_by("code"))
        for i, r in enumerate(therapy):
            Result.objects.create(cycle=cls.cycle, resident=r, data=platform({"s1": 60, "s2": 75}))
            Result.objects.create(cycle=cls.later, resident=r,
                                  data=platform({"s1": 80, "s2": 65}, critical=3 if i == 0 else 0))
        for r in Resident.objects.filter(direction="surgery"):
            Result.objects.create(cycle=cls.later, resident=r, data=platform({"s1": 11, "s2": 12}))

    def page(self, user=None, query=""):
        self.client.force_login(user or self.rector)
        return self.client.get("/residency/program/" + query)

    def therapy(self, page):
        return next(d for d in page.context["directions"] if d["code"] == "therapy")

    def test_sections_by_cycle_with_dynamics_and_low_flag(self):
        page = self.page()
        self.assertEqual(page.status_code, 200)
        t = self.therapy(page)
        self.assertEqual([c["cycle"].title for c in t["columns"]], ["Пилот", "Второй цикл"])  # по дате экзамена
        rows = {r["title"]: r for r in t["sections"]}
        heart, lungs = rows["Сердечно-сосудистые заболевания"], rows["Органы дыхания"]
        self.assertEqual((heart["values"], heart["delta"], heart["low"]), ([60.0, 80.0], 20.0, False))
        self.assertEqual((lungs["values"], lungs["delta"], lungs["low"]), ([75.0, 65.0], -10.0, True))
        # Безопасность: 1 из 6 с критическими ошибками во втором цикле.
        self.assertEqual([c["critical_share"] for c in t["columns"]], [0.0, 16.7])
        self.assertEqual(page.context["low"], [("Терапия (внутренние болезни)", "Органы дыхания", 65.0)])
        self.assertContains(page, "Органы дыхания")

    def test_small_direction_not_shown(self):
        page = self.page()
        surgery = next(d for d in page.context["directions"] if d["code"] == "surgery")
        self.assertEqual((surgery["columns"], surgery["small"]), ([], 1))
        self.assertNotContains(page, "Острый живот")  # баллы двух хирургов не раскрываются

    def test_threshold_not_set_means_cannot_check(self):
        Setting.objects.create(key="imca_program_min", value="0")
        page = self.page()
        self.assertIsNone(page.context["threshold"])
        self.assertFalse(any(r["low"] for r in self.therapy(page)["sections"]))
        self.assertEqual(page.context["low"], [])
        self.assertContains(page, "Порог освоения раздела не задан")

    def test_departments_and_years_only_as_groups(self):
        Resident.objects.filter(code__in=["T0", "T1", "T2"]).update(year=2)
        t = self.therapy(self.page())
        self.assertEqual([g["title"] for g in t["units"]], ["Кафедра терапии"])
        # 3 + 3 ординатора: каждая группа года меньше 5 — не показаны («прочие годы» = всё направление, не сравнение).
        self.assertEqual(t["years"], [])
        Resident.objects.update(year=1)
        self.assertEqual([(g["title"], g["n"]) for g in self.therapy(self.page())["years"]], [("1-й год обучения", 6)])

    def test_access_and_scope(self):
        self.assertEqual(self.page(self.teacher).status_code, 403)
        # Заведующий кафедрой терапии видит только свою кафедру.
        page = self.page(self.head1)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(self.therapy(page)["columns"]), 2)

    def test_training_cycle_hidden_once_real_results_exist(self):
        Cycle.objects.filter(pk=self.cycle.pk).update(is_demo=True)
        t = self.therapy(self.page())
        self.assertEqual([c["cycle"].title for c in t["columns"]], ["Второй цикл"])  # учебный пример не смешан с настоящим

    def test_excel_export(self):
        r = self.page(query="?format=xlsx")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])
        from io import BytesIO

        from openpyxl import load_workbook

        ws = load_workbook(BytesIO(r.content)).active
        cells = [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]
        self.assertIn("Органы дыхания", cells)
        self.assertIn(65.0, cells)


class ProgramTicketTests(ResidencyBase):
    """Билеты: разделы — по спецификации ключей, части билета и надёжность теста по каждому билету."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tc = Cycle.objects.create(title="Билеты", exam_date=date(2027, 5, 1), kind=Cycle.Kind.TICKET)
        items = [{"bank": i, "code": "КАР" if i < 15 else "ДЫХ", "level": "Б", "key": "A"} for i in range(30)]
        TicketKey.objects.create(cycle=cls.tc, direction="therapy", number=1, items=items,
                                 maxima={"cca": 30, "kfq": 18, "int": 18, "urg": 16},
                                 codes={"КАР": "Сердечно-сосудистые заболевания", "ДЫХ": "Органы дыхания"})
        for i, r in enumerate(Resident.objects.filter(direction="therapy").order_by("code")):
            Result.objects.create(cycle=cls.cycle, resident=r, data=platform({"s1": 60, "s2": 75}))
            right = 12 + 3 * i
            Result.objects.create(cycle=cls.tc, resident=r, data={
                "ticket": 1, "answers": ["A"] * right + ["B"] * (30 - right),
                "parts": {"cca": 20, "kfq": 12, "int": 12, "urg": 8}, "critical": 0})

    def test_ticket_parts_and_reliability(self):
        self.client.force_login(self.director)
        page = self.client.get("/residency/program/")
        t = next(d for d in page.context["directions"] if d["code"] == "therapy")
        parts = {r["code"]: r for r in t["parts"]}
        self.assertEqual(parts["urg"]["values"], [None, 50.0])  # в цикле платформы частей билета нет
        self.assertTrue(parts["urg"]["low"])
        # Один и тот же раздел программы в цикле платформы и в билетах — одна строка (по названию раздела).
        heart = next(r for r in t["sections"] if r["title"] == "Сердечно-сосудистые заболевания")
        self.assertEqual(heart["values"], [60.0, 96.7])
        rel = [x for x in page.context["reliability"] if x["cycle"] == self.tc]
        self.assertEqual([(x["key"].number, x["n"]) for x in rel], [(1, 6)])
        self.assertIsNotNone(rel[0]["alpha"])
