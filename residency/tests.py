"""Ординатура (IMCA): расчёт по примерам Положения, загрузка файлов, права доступа, групповой отчёт."""

from datetime import date
from io import BytesIO

from django.test import TestCase

from residency import imca

S = {"imca_w_sba": 40, "imca_w_tasks": 30, "imca_w_kfq": 20, "imca_w_case": 10, "imca_w_block1": 40, "imca_w_block2": 60,
     "imca_s1": 50, "imca_s2": 70, "imca_s3": 85, "imca_safety_min": 70, "imca_max_critical": 2, "imca_min_group": 5}


class CalculationTests(TestCase):
    def test_block_score_example_8_7(self):
        # Положение п. 8.7: SBA 38/50, задачи 13/20, KFQ 12,5/20, кейс 4/6 → 69,1 %.
        parts = {"sba": imca.pct(38, 50), "tasks": imca.pct(13, 20), "kfq": imca.pct(12.5, 20), "case": imca.pct(4, 6)}
        self.assertAlmostEqual(imca.weighted(parts, {"sba": 40, "tasks": 30, "kfq": 20, "case": 10}), 69.07, places=2)

    def test_scaling_example_9_6(self):
        # Положение п. 9.6: S = 47, 63, 79; 69,1 % → 75,7 шкальных баллов, уровень 3.
        y = imca.scale(69.1, 47, 63, 79)
        self.assertAlmostEqual(y, 75.7, places=1)
        self.assertEqual(imca.level_of(y), 3)
        self.assertEqual([round(imca.scale(x, 47, 63, 79)) for x in (47, 63, 79, 100, 0)], [50, 70, 85, 100, 0])

    def test_standards_must_increase(self):
        with self.assertRaises(ValueError):
            imca.scale(60, 70, 60, 80)

    def test_safety_rule_caps_level(self):
        # Правило безопасности (п. 9.7): высокий балл не компенсирует опасные ошибки.
        std = (50, 70, 85)
        ok = imca.block(90, std, safety=80, safety_min=70, critical=1, max_critical=2)
        self.assertEqual((ok["level"], ok["capped"]), (4, []))
        low = imca.block(90, std, safety=60, safety_min=70, critical=0, max_critical=2)
        self.assertEqual((low["level"], low["capped"]), (2, ["safety"]))
        crit = imca.block(90, std, safety=90, safety_min=70, critical=3, max_critical=2)
        self.assertEqual((crit["level"], crit["capped"]), (2, ["critical"]))
        # Нет данных о безопасности — проверить нельзя, а не «норма».
        unknown = imca.block(90, std, safety=None, safety_min=70, critical=None, max_critical=2)
        self.assertEqual((unknown["level"], unknown["capped"]), (2, ["no_safety_data"]))

    def test_borderline_only_with_sem(self):
        std = (50, 70, 85)
        self.assertIsNone(imca.block(71, std, 80, 70, 0, 2)["borderline"])
        self.assertTrue(imca.block(71, std, 80, 70, 0, 2, sem=2)["borderline"])
        self.assertFalse(imca.block(77, std, 80, 70, 0, 2, sem=2)["borderline"])

    def test_final_capped_if_block_level_1(self):
        b1 = {"scaled": 45.0, "level": 1}
        b2 = {"scaled": 95.0, "level": 4}
        self.assertEqual(imca.final(b1, b2, 40, 60), {"scaled": 75.0, "level": 2})
        self.assertEqual(imca.final({"scaled": 80.0, "level": 3}, b2, 40, 60)["level"], 4)

    def test_missing_component_means_no_score(self):
        self.assertIsNone(imca.weighted({"sba": 80, "tasks": None, "kfq": 70, "case": 60},
                                        {"sba": 40, "tasks": 30, "kfq": 20, "case": 10}))
        self.assertIsNone(imca.pct(5, 0))

    def test_deficits_lowest_first_max_five(self):
        d = imca.deficits({"d1": 80, "d2": 40, "d3": 55, "d4": 69.9, "d5": 30, "d6": 60, "d7": 65}, 70)
        self.assertEqual([k for k, _ in d], ["d5", "d2", "d3", "d6", "d7"])


from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from accounts.models import Role, RoleAssignment, User  # noqa: E402
from core.models import AuditLog  # noqa: E402
from org.models import OrgUnit  # noqa: E402
from residency.importer import RESULT_COLUMNS  # noqa: E402
from residency.models import Cycle, Resident, Result, TicketKey  # noqa: E402


def xlsx(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("f.xlsx", buf.getvalue())


MAX = ["Максимум", ""] + [50, 20, 20, 6, "", "", 40, 20, 20, 6, "", ""] + [""] * 21


def row(code, sba=38, safety=80, critical=0, d3=60):
    return [code, "ru", sba, 13, 12.5, 4, safety, critical, 30, 14, 13, 4, safety, critical,
            72, 70, d3, 75, 68, 66, 74, 80, 70, 64, 69, 71, 66, 74, 69, 60, 67, 70, 68, 71, "тема"]


class ResidencyBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        uni = OrgUnit.objects.create(kind="university", name="ТГМУ")
        fac = OrgUnit.objects.create(kind="faculty", name="Факультет", parent=uni)
        cls.dep1 = OrgUnit.objects.create(kind="department", name="Кафедра терапии", parent=fac)
        cls.dep2 = OrgUnit.objects.create(kind="department", name="Кафедра хирургии", parent=fac)

        def user(email, role, unit):
            u = User.objects.create_user(email, "pass12345!", full_name=email)
            RoleAssignment.objects.create(user=u, role=role, org_unit=unit)
            return u

        cls.director = user("d@x.tj", Role.DIRECTOR, uni)
        cls.head1 = user("h1@x.tj", Role.HEAD, cls.dep1)
        cls.rector = user("r@x.tj", Role.RECTOR, uni)
        cls.teacher = user("t@x.tj", Role.TEACHER, cls.dep1)
        for i in range(6):
            Resident.objects.create(code=f"T{i}", full_name=f"Терапевт {i}", org_unit=cls.dep1, specialty="Терапия",
                                    direction="therapy")
        for i in range(2):
            Resident.objects.create(code=f"S{i}", full_name=f"Хирург {i}", org_unit=cls.dep2, specialty="Хирургия",
                                    direction="surgery")
        cls.cycle = Cycle.objects.create(title="Пилот", exam_date=date(2027, 3, 1))

    def upload(self, rows):
        self.client.force_login(self.director)
        return self.client.post(f"/residency/cycles/{self.cycle.pk}/upload/", {"file": xlsx(rows)})


class ResidencyViewTests(ResidencyBase):

    def test_upload_and_profile_numbers(self):
        rows = [RESULT_COLUMNS, MAX] + [row(f"T{i}") for i in range(6)] + [row("S0"), row("S1", safety=50)]
        r = self.upload(rows)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        self.assertEqual(Result.objects.count(), 8)
        self.assertTrue(AuditLog.objects.filter(description__contains="загружены результаты (8)").exists())
        res = Result.objects.get(resident__code="T0")
        page = self.client.get(f"/residency/results/{res.pk}/")
        self.assertEqual(page.status_code, 200)
        self.assertAlmostEqual(page.context["ev"]["b1"]["primary"], 69.1, places=1)  # пример п. 8.7
        # Клиническое мышление 60 % < 70 % — дефицит в профиле.
        self.assertIn("d3", [k for k, _ in page.context["ev"]["deficits"]])

    def test_bad_file_rejected_whole_with_line_numbers(self):
        rows = [RESULT_COLUMNS, MAX, row("T0"), row("NOPE"), row("T1", sba=99)]
        r = self.upload(rows)
        self.assertEqual(r.status_code, 200)
        errors = " ".join(r.context["form"].errors["file"])
        self.assertIn("Строка 4", errors)  # неизвестный код
        self.assertIn("Строка 5", errors)  # балл больше максимума
        self.assertEqual(Result.objects.count(), 0)

    def test_access_by_role(self):
        self.upload([RESULT_COLUMNS, MAX] + [row(f"T{i}") for i in range(6)] + [row("S0"), row("S1")])
        t0 = Result.objects.get(resident__code="T0")
        s0 = Result.objects.get(resident__code="S0")
        # Заведующий видит профиль своего ординатора, но не чужой кафедры.
        self.client.force_login(self.head1)
        self.assertEqual(self.client.get(f"/residency/results/{t0.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/residency/results/{s0.pk}/").status_code, 403)
        # Ректор — только групповой отчёт, без индивидуальных профилей.
        self.client.force_login(self.rector)
        page = self.client.get(f"/residency/cycles/{self.cycle.pk}/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["rows"], [])
        self.assertNotContains(page, "Терапевт 0")
        self.assertEqual(self.client.get(f"/residency/results/{t0.pk}/").status_code, 403)
        # Преподаватель раздела не видит; загружать может только Центр.
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get("/residency/").status_code, 403)
        self.client.force_login(self.head1)
        self.assertEqual(self.client.get(f"/residency/cycles/{self.cycle.pk}/upload/").status_code, 403)

    def test_small_groups_merged_or_hidden(self):
        self.upload([RESULT_COLUMNS, MAX] + [row(f"T{i}") for i in range(6)] + [row("S0"), row("S1")])
        self.client.force_login(self.rector)
        page = self.client.get(f"/residency/cycles/{self.cycle.pk}/")
        titles = [g["title"] for g in page.context["by_unit"]]
        self.assertEqual(titles, ["Кафедра терапии"])  # хирургия: 2 < 5 — не показана
        self.assertEqual(page.context["hidden"], 2)

    def test_standards_from_panel_change_levels(self):
        self.upload([RESULT_COLUMNS, MAX] + [row("T0")])
        res = Result.objects.get()
        self.client.force_login(self.director)
        before = self.client.get(f"/residency/results/{res.pk}/").context["ev"]["b1"]
        self.assertEqual(before["level"], 2)  # 69,1 % < предварительного S2 = 70
        r = self.client.post(f"/residency/cycles/{self.cycle.pk}/edit/", {
            "title": "Пилот", "kind": "platform", "exam_date": "2027-03-01", "b1_s1": "47", "b1_s2": "63", "b1_s3": "79",
            "b2_s1": "47", "b2_s2": "63", "b2_s3": "79", "sem1": "", "sem2": "", "note": ""})
        self.assertEqual(r.status_code, 302)
        after = self.client.get(f"/residency/results/{res.pk}/").context["ev"]["b1"]
        self.assertEqual((after["scaled"], after["level"]), (75.7, 3))  # пример п. 9.6

    def test_cycle_form_rejects_unordered_standards(self):
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{self.cycle.pk}/edit/", {
            "title": "Пилот", "exam_date": "2027-03-01", "b1_s1": "70", "b1_s2": "60", "b1_s3": "80"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["form"].errors)

    def test_residents_import(self):
        self.client.force_login(self.director)
        rows = [["code", "full_name", "department", "specialty", "year", "direction", "curator"],
                ["N1", "Новый Ординатор", "Кафедра хирургии", "Урология", 2, "Общая хирургия", "Куратор А."],
                ["T0", "Терапевт Ноль", "кафедра терапии", "Кардиология", 1, "therapy", ""]]
        r = self.client.post("/residency/residents/import/", {"file": xlsx(rows)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Resident.objects.get(code="N1").direction, "surgery")
        self.assertEqual(Resident.objects.get(code="T0").specialty, "Кардиология")
        bad = [rows[0], ["X", "Х", "Нет такой", "—", 3, "что-то", ""]]
        r = self.client.post("/residency/residents/import/", {"file": xlsx(bad)})
        self.assertIn("Строка 2", " ".join(r.context["form"].errors["file"]))

    def test_templates_download(self):
        self.client.force_login(self.director)
        for url in ("/residency/results-template.xlsx", "/residency/residents/template.xlsx"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_head_writes_plan_logged(self):
        self.upload([RESULT_COLUMNS, MAX] + [row("T0")])
        res = Result.objects.get()
        self.client.force_login(self.head1)
        r = self.client.post(f"/residency/results/{res.pk}/plan/", {"plan": "ЭКГ при ОКС; повтор через 4 мес."})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(AuditLog.objects.filter(description__startswith="План развития").exists())


class Block2SectionTests(ResidencyBase):
    """Разделы Блока II по направлению (Концепция п. 11.2, 11.4; Ф-9 разд. 5): столбцы s1…s11 читаются по направлению ординатора."""

    def rows_with_sections(self, s1_low=None):
        out = [RESULT_COLUMNS, MAX]  # столбцы s1…s11 идут после topics
        for i in range(6):
            out.append(row(f"T{i}") + [s1_low if (s1_low is not None and i == 0) else 80, 75, 72])
        out.append(row("S0") + [90, 85, 66])
        return out

    def test_profile_shows_sections_of_own_direction(self):
        r = self.upload(self.rows_with_sections(s1_low=40))
        self.assertEqual(r.status_code, 302)
        res = Result.objects.get(resident__code="T0")
        self.assertEqual(res.data["sections"], {"s1": 40.0, "s2": 75.0, "s3": 72.0})
        page = self.client.get(f"/residency/results/{res.pk}/")
        self.assertContains(page, "Сердечно-сосудистые заболевания")  # терапия, раздел 1
        self.assertNotContains(page, "Острый живот")
        # Раздел ниже стандарта уровня 3 Блока II — в дефицитах.
        self.assertIn("s1", [k for k, _ in page.context["ev"]["deficits"]])
        surg = Result.objects.get(resident__code="S0")
        self.assertContains(self.client.get(f"/residency/results/{surg.pk}/"), "Острый живот")

    def test_unknown_section_for_direction_rejected(self):
        # У терапии 9 разделов: столбец s11 с баллом — ошибка в файле, а не молча потерянное значение.
        rows = [RESULT_COLUMNS, MAX, row("T0") + [""] * 10 + [70]]
        r = self.upload(rows)
        self.assertEqual(r.status_code, 200)
        self.assertIn("s11", " ".join(r.context["form"].errors["file"]))

    def test_group_report_sections_per_direction(self):
        self.upload(self.rows_with_sections())
        self.client.force_login(self.rector)
        page = self.client.get(f"/residency/cycles/{self.cycle.pk}/")
        therapy = [g for g in page.context["by_dir"] if g["sections"]]
        self.assertEqual(len(therapy), 1)
        self.assertEqual(therapy[0]["sections"][0][1], 80.0)  # средний «Сердечно-сосудистые заболевания»
        self.assertContains(page, "Сердечно-сосудистые заболевания")


def key_docx(title="Терапия (вымышленный пример) — билеты № 1–2", tickets=None, maxima=(30, 15, 15, 16), n=30, refs=None):
    """Вымышленный файл ключей той же структуры, что у комиссии: таблица разделов, спецификация, ключи SBA по билетам."""
    import docx

    tickets = tickets or {1: "A" * n, 2: "B" * n}
    d = docx.Document()
    for p in ("IMCA — Independent Medical Competence Assessment", "Ключи, эталонные ответы и критерии оценивания", title):
        d.add_paragraph(p)
    rows = [("Раздел", "Заданий", "За 1", "Макс."), ("SBA", str(n), "1", str(n)),
            ("Клинические ситуационные задачи", "3", "10", str(maxima[0])), ("KFQ", "3", "5", str(maxima[1])),
            ("Интерпретация диагностических данных", "3", "5", str(maxima[2])),
            ("Неотложные клинические состояния", "2", "8", str(maxima[3]))]
    t = d.add_table(rows=0, cols=4)
    for r in rows:
        cells = t.add_row().cells
        for c, v in zip(cells, r):
            c.text = v
    t = d.add_table(rows=0, cols=2)
    for r in (("Код", "Содержательное направление"), ("КАР", "Кардиология"), ("ДЫХ", "Органы дыхания")):
        cells = t.add_row().cells
        cells[0].text, cells[1].text = r
    for num, letters in tickets.items():
        d.add_paragraph(f"БИЛЕТ № {num}. Ключи и эталоны")
        t = d.add_table(rows=1, cols=5)
        for c, v in zip(t.rows[0].cells, ("№ билета", "№ банка", "Тема / сложность", "Ответ", "Текст")):
            c.text = v
        for i, a in enumerate(letters, start=1):
            cells = t.add_row().cells
            for c, v in zip(cells, (str(i), str(100 + i), ("КАР" if i <= n // 2 else "ДЫХ") + " / Б", a,
                                    f"вариант {a} к заданию {i}")):
                c.text = v
        for task_n, task_title, critical, answers_ in (refs or {}).get(num, []):
            d.add_paragraph(f"Задание {task_n}. {task_title} (10 баллов)")
            d.add_paragraph(f"Критическая ошибка: {critical}")
            t = d.add_table(rows=1, cols=3)
            for c, v in zip(t.rows[0].cells, ("№ вопроса", "Эталонный ответ", "Баллы")):
                c.text = v
            for j, (ans, mx) in enumerate(answers_, start=1):
                cells = t.add_row().cells
                cells[0].text, cells[1].text, cells[2].text = str(j), ans, f"0–{mx}"
    buf = BytesIO()
    d.save(buf)
    return SimpleUploadedFile("keys.docx", buf.getvalue())


TICKET_HEAD = ["code", "ticket"] + [str(i) for i in range(1, 31)] + ["cca", "kfq", "int", "urg", "critical", "topics"]


def answers(code, ticket=1, right=24, cca=24, kfq=12, intp=12, urg=12, critical=0):
    letter = "A" if ticket == 1 else "B"
    return [code, ticket] + [letter] * right + ["C"] * (30 - right) + [cca, kfq, intp, urg, critical, ""]


class TicketCalculationTests(TestCase):
    ITEMS = [{"code": "КАР" if i < 15 else "ДЫХ", "key": "A"} for i in range(30)]
    MAXIMA = {"cca": 30, "kfq": 18, "int": 18, "urg": 16}

    def test_example_from_keys_80_of_112(self):
        # Ключи билетов, разд. 1: 80 баллов из 112 = 71,43 % → группа 3 (если безопасность в порядке).
        data = {"answers": ["A"] * 24 + ["B"] * 6, "parts": {"cca": 22, "kfq": 12, "int": 10, "urg": 12}, "critical": 0}
        ev = imca.ticket(data, self.ITEMS, self.MAXIMA, (50, 70, 85), None, S)
        self.assertEqual(ev["b2"]["total"], 80)
        self.assertAlmostEqual(ev["b2"]["primary"], 71.4, places=1)
        self.assertEqual(ev["final"]["level"], 3)
        self.assertEqual(ev["sections"], {"КАР": 100.0, "ДЫХ": 60.0})
        self.assertIn(("ДЫХ", 60.0), ev["deficits"])

    def test_safety_section_v_caps_level(self):
        data = {"answers": ["A"] * 30, "parts": {"cca": 30, "kfq": 18, "int": 18, "urg": 8}, "critical": 0}
        ev = imca.ticket(data, self.ITEMS, self.MAXIMA, (50, 70, 85), None, S)
        self.assertEqual((ev["b2"]["safety"], ev["final"]["level"], ev["b2"]["capped"]), (50.0, 2, ["safety"]))
        data["parts"]["urg"], data["critical"] = 16, 3
        self.assertEqual(imca.ticket(data, self.ITEMS, self.MAXIMA, (50, 70, 85), None, S)["b2"]["capped"], ["critical"])
        data["critical"] = None  # критические ошибки не внесены — проверить нельзя
        self.assertEqual(imca.ticket(data, self.ITEMS, self.MAXIMA, (50, 70, 85), None, S)["b2"]["capped"], ["no_safety_data"])


class TicketCycleTests(ResidencyBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tc = Cycle.objects.create(title="Билеты", exam_date=date(2027, 4, 1), kind=Cycle.Kind.TICKET)

    def post(self, path, f, user=None):
        self.client.force_login(user or self.director)
        return self.client.post(f"/residency/cycles/{self.tc.pk}/{path}/", {"file": f})

    def load(self, rows):
        self.assertEqual(self.post("keys", key_docx()).status_code, 302)
        return self.post("upload", xlsx(rows))

    def test_keys_parsed_and_logged(self):
        r = self.post("keys", key_docx())
        self.assertEqual(r.status_code, 302)
        k = TicketKey.objects.get(cycle=self.tc, direction="therapy", number=1)
        self.assertEqual((len(k.items), k.items[0], k.maxima), (30, {"bank": 101, "code": "КАР", "level": "Б", "key": "A",
                                                                                        "answer": "вариант A к заданию 1"},
                                                                {"cca": 30.0, "kfq": 15.0, "int": 15.0, "urg": 16.0}))
        self.assertEqual(TicketKey.objects.filter(cycle=self.tc).count(), 2)
        self.assertTrue(AuditLog.objects.filter(description__contains="ключи билетов (therapy, № 1, 2)").exists())

    def test_bad_key_file_rejected(self):
        r = self.post("keys", key_docx(title="Без направления"))
        self.assertIn("направление", " ".join(r.context["form"].errors["file"]))
        r = self.post("keys", key_docx(tickets={1: "A" * 29 + "Z"}))
        self.assertIn("A–E", " ".join(r.context["form"].errors["file"]))
        self.assertFalse(TicketKey.objects.exists())

    def test_answers_profile_and_group_report(self):
        rows = [TICKET_HEAD] + [answers(f"T{i}", ticket=1 + i % 2) for i in range(6)]
        r = self.load(rows)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        res = Result.objects.get(cycle=self.tc, resident__code="T0")
        page = self.client.get(f"/residency/results/{res.pk}/")
        ev = page.context["ev"]
        # 24 + 24 + 12 + 12 + 12 = 84 из 30 + 30 + 15 + 15 + 16 = 106 → 79,2 %; раздел V 12/16 = 75 % → уровень 3.
        self.assertEqual((ev["b2"]["total"], ev["b2"]["total_max"], ev["final"]["level"]), (84, 106, 3))
        self.assertAlmostEqual(ev["b2"]["primary"], 79.2, places=1)
        self.assertContains(page, "Кардиология")
        cycle = self.client.get(f"/residency/cycles/{self.tc.pk}/")
        self.assertEqual(cycle.context["total"]["levels"], [0, 0, 6, 0])
        self.assertEqual(dict(cycle.context["by_dir"][0]["sections"]), {"Кардиология": 100.0, "Органы дыхания": 60.0})

    def test_bad_answers_rejected_whole(self):
        rows = [TICKET_HEAD, answers("T0"), answers("T1", ticket=7), answers("T2", urg=17),
                answers("T3")[:2] + ["Q"] + answers("T3")[3:]]
        r = self.load(rows)
        errors = " ".join(r.context["form"].errors["file"])
        for part in ("Строка 3", "ключ этого билета", "Строка 4", "urg", "Строка 5", "задание 1"):
            self.assertIn(part, errors)
        self.assertFalse(Result.objects.filter(cycle=self.tc).exists())

    def test_items_analysis_for_centre_only(self):
        rows = [TICKET_HEAD] + [answers(f"T{i}", ticket=1, right=10 + 3 * i) for i in range(6)]
        self.load(rows)
        page = self.client.get(f"/residency/cycles/{self.tc.pk}/items/")
        t = page.context["tables"][0]
        self.assertEqual((t["n"], len(t["items"]), t["items"][0]["bank"]), (6, 30, 101))
        self.assertEqual(t["items"][0]["p"], 1.0)
        self.assertIn("easy", t["items"][0]["flags"])
        self.assertContains(page, "меньше 30")  # мало ответов — предупреждение
        self.client.force_login(self.head1)
        self.assertEqual(self.client.get(f"/residency/cycles/{self.tc.pk}/items/").status_code, 403)

    def test_kind_locked_after_results(self):
        self.load([TICKET_HEAD, answers("T0")])
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{self.tc.pk}/edit/", {"title": "Билеты", "kind": "platform",
                                                                        "exam_date": "2027-04-01"})
        self.assertIn("kind", r.context["form"].errors)

    def test_answers_template(self):
        self.post("keys", key_docx())
        r = self.client.get(f"/residency/cycles/{self.tc.pk}/answers-template.xlsx")
        from openpyxl import load_workbook

        ws = load_workbook(BytesIO(r.content)).worksheets[0]
        self.assertEqual([c.value for c in ws[1]][:3] + [c.value for c in ws[1]][-6:],
                         ["code", "ticket", "1", "cca", "kfq", "int", "urg", "critical", "topics"])
