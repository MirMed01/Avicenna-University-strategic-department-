"""Экзамен по билетам в системе: тексты билетов, коды, прохождение ординатором, привязка к устройству, время,
слепая проверка открытых заданий, права. Все данные вымышленные."""

from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from accounts.models import Role, RoleAssignment, User
from core.models import AuditLog
from residency import keys, online
from residency.models import Cycle, Mark, Pass, Result, TicketKey
from residency.tests import ResidencyBase, key_docx

# Открытые задания вымышленного билета: (номер, раздел, [(эталон, максимум)]). Суммы = максимумы 30/15/15/16.
TASKS = [(31, "II", [("эталон 31-1", 15), ("эталон 31-2", 15)]), (32, "III", [("эталон 32-1", 15)]),
         (33, "IV", [("эталон 33-1", 15)]), (34, "V", [("эталон 34-1", 8), ("эталон 34-2", 8)])]
REFS = {n: [(t, f"Тема {t}", f"опасное действие {t}", ans) for t, _, ans in TASKS] for n in (1, 2)}


def tickets_docx(tickets=(1, 2), n=30, tasks=TASKS, title="Терапия (вымышленный пример)", wrong=None):
    """Вымышленный экземпляр билета ординатора: раздел I (SBA, варианты через перенос строки) и открытые задания."""
    import docx

    d = docx.Document()
    for p in ("IMCA — Independent Medical Competence Assessment", title):
        d.add_paragraph(p)
    for num in tickets:
        d.add_paragraph(f"ЭКЗАМЕНАЦИОННЫЙ БИЛЕТ № {num}")
        d.add_paragraph("I. Тестовые задания с одним верным ответом")
        for i in range(1, n + 1):
            p = d.add_paragraph(f"{i}. Вымышленное условие задания {i}?")
            for letter in "ABCDE":
                text = f"вариант {letter} к заданию {i}"
                if wrong == (num, i, letter):
                    text = "совсем другой текст"
                r = p.add_run()
                r.add_break()
                r.add_text(f"{letter}. {text}")
        section = None
        for t, sec, ans in tasks:
            if sec != section:
                d.add_paragraph(f"{sec}. Раздел билета")
                section = sec
            d.add_paragraph(f"Задание {t}. (Максимум {sum(m for _, m in ans)} баллов)")
            d.add_paragraph("Клиническая ситуация")
            d.add_paragraph(f"Вымышленная ситуация к заданию {t}.")
            tb = d.add_table(rows=2, cols=2)
            tb.rows[0].cells[0].text, tb.rows[0].cells[1].text = "Показатель", "Значение"
            tb.rows[1].cells[0].text, tb.rows[1].cells[1].text = "Пульс", "88"
            d.add_paragraph("Вопросы")
            for j in range(1, len(ans) + 1):
                d.add_paragraph(f"{j}. Вымышленный вопрос {j} к заданию {t}")
    buf = BytesIO()
    d.save(buf)
    return SimpleUploadedFile("tickets.docx", buf.getvalue())


class OnlineBase(ResidencyBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        now = timezone.now()
        cls.tc = Cycle.objects.create(title="Экзамен в системе", kind=Cycle.Kind.TICKET, exam_date=now.date(),
                                      opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=3), duration=90)
        ou = cls.dep1.parent.parent

        def user(email, role):
            u = User.objects.create_user(email, "pass12345!", full_name=email)
            RoleAssignment.objects.create(user=u, role=role, org_unit=ou)
            return u

        cls.expert = user("e@x.tj", Role.EXPERT)
        cls.external = user("x@x.tj", Role.EXTERNAL)

    def setUp(self):
        self.client.force_login(self.director)
        base = f"/residency/cycles/{self.tc.pk}"
        self.assertEqual(self.client.post(f"{base}/keys/", {"file": key_docx(refs=REFS)}).status_code, 302)
        r = self.client.post(f"{base}/texts/", {"file": tickets_docx()})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        self.client.post(f"{base}/online/", {"action": "issue"})
        self.client.logout()

    def take(self, p, client=None, right=True, finish=True):
        """Ординатор проходит билет: SBA — верно (или неверно), открытые — короткие ответы."""
        c = client or self.client_class()
        r = c.post(f"/e/{p.code}/", {"confirm": "1"})
        self.assertEqual(r.status_code, 302)
        p.refresh_from_db()
        k = online.key_of(p)
        for n, (kind, i) in enumerate(online.items(p, k), start=1):
            if kind == "sba":
                want = k.items[i]["key"] if right else ("E" if k.items[i]["key"] != "E" else "D")
                shown = "ABCDE"[p.order["o"][i].index(want)]
                c.post(f"/e/{p.code}/{n}/", {"a": shown})
            else:
                task = k.tasks[i]
                c.post(f"/e/{p.code}/{n}/", {f"q{j}": f"ответ на вопрос {j}" for j in range(len(task["questions"]))})
        if finish:
            self.assertContains(c.post(f"/e/{p.code}/finish/", {"confirm": "1"}), "Ответы приняты")
        p.refresh_from_db()
        return c


class TextsAndCodesTests(OnlineBase):
    def test_texts_stored_and_checked_against_key(self):
        k = TicketKey.objects.get(cycle=self.tc, direction="therapy", number=1)
        self.assertEqual((len(k.questions), len(k.tasks)), (30, 4))
        self.assertEqual(k.questions[0]["options"]["C"], "вариант C к заданию 1")
        self.assertEqual(k.tasks[0]["part"], "cca")
        self.assertEqual(k.tasks[0]["blocks"][1], {"table": [["Показатель", "Значение"], ["Пульс", "88"]]})
        self.assertEqual(k.refs["31"]["answers"][1], {"answer": "эталон 31-2", "max": 15.0})
        self.assertTrue(AuditLog.objects.filter(description__contains="тексты билетов (therapy").exists())

    def test_text_not_matching_key_rejected_whole(self):
        TicketKey.objects.update(questions=[], tasks=[])
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{self.tc.pk}/texts/", {"file": tickets_docx(wrong=(2, 5, "B"))})
        self.assertIn("задание 5", " ".join(r.context["form"].errors["file"]))
        self.assertFalse(TicketKey.objects.exclude(questions=[]).exists())  # билет № 1 тоже не принят

    def test_open_tasks_must_match_reference_points(self):
        TicketKey.objects.update(questions=[], tasks=[])
        self.client.force_login(self.director)
        bad = [(31, "II", [("э", 15)])] + TASKS[1:]  # в билете один вопрос, в ключе — два
        r = self.client.post(f"/residency/cycles/{self.tc.pk}/texts/", {"file": tickets_docx(tasks=bad)})
        self.assertIn("задание 31", " ".join(r.context["form"].errors["file"]))

    def test_texts_need_keys_first(self):
        TicketKey.objects.all().delete()
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{self.tc.pk}/texts/", {"file": tickets_docx()})
        self.assertIn("сначала загрузите ключ", " ".join(r.context["form"].errors["file"]))

    def test_codes_issued_once_and_balanced(self):
        passes = list(Pass.objects.filter(cycle=self.tc))
        # Ключи и тексты есть только для терапии: коды получают 6 терапевтов, хирурги — нет.
        self.assertEqual(len(passes), 6)
        self.assertEqual(sorted(p.ticket for p in passes), [1, 1, 1, 2, 2, 2])
        self.assertEqual(len({p.code for p in passes}), 6)
        self.assertEqual(len({p.blind for p in passes}), 6)
        self.client.force_login(self.director)
        self.client.post(f"/residency/cycles/{self.tc.pk}/online/", {"action": "issue"})
        self.assertEqual(Pass.objects.filter(cycle=self.tc).count(), 6)

    def test_issue_without_new_people_explains_room_code(self):
        # Живой случай: нажали «Выдать коды», а ординаторов в системе нет — кнопка молчала.
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{self.tc.pk}/online/", {"action": "issue"}, follow=True)
        self.assertContains(r, "Новых кодов нет")
        self.assertContains(r, "Вход без карточек")

    def test_cards_with_qr(self):
        self.client.force_login(self.director)
        page = self.client.get(f"/residency/cycles/{self.tc.pk}/cards/")
        p = Pass.objects.filter(cycle=self.tc).first()
        self.assertContains(page, f"<code>{p.code}</code>")
        self.assertContains(page, "<svg")

    def test_parse_tickets_direct(self):
        parsed = keys.parse_tickets(tickets_docx(tickets=(1,)))
        self.assertEqual(parsed["direction"], "therapy")
        self.assertEqual(len(parsed["tickets"][1]), 30)
        self.assertEqual(parsed["tickets"][1][0]["stem"], "Вымышленное условие задания 1?")
        self.assertEqual([t["part"] for t in parsed["tasks"][1]], ["cca", "kfq", "int", "urg"])
        self.assertEqual(parsed["tasks"][1][3]["questions"], ["Вымышленный вопрос 1 к заданию 34",
                                                              "Вымышленный вопрос 2 к заданию 34"])


class ResidentFlowTests(OnlineBase):
    def test_full_attempt_saves_original_letters(self):
        p = Pass.objects.filter(cycle=self.tc, ticket=2).first()
        self.take(p)
        self.assertIsNotNone(p.finished_at)
        res = Result.objects.get(cycle=self.tc, resident=p.resident)
        self.assertEqual(res.data["answers"], ["B"] * 30)  # ключ билета № 2 — все «B», порядок показа перемешан
        self.assertEqual(res.data["ticket"], 2)
        self.assertNotIn("parts", res.data)  # открытые задания ещё не проверены
        self.client.force_login(self.director)
        page = self.client.get(f"/residency/results/{res.pk}/")
        self.assertTrue(page.context["ev"]["incomplete"])
        self.assertEqual(page.context["ev"]["sba"], 100.0)
        self.assertContains(page, "проверяют экзаменаторы")

    def test_entry_page_and_code_redirect(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        self.assertEqual(self.client.get("/e/").status_code, 200)
        self.assertRedirects(self.client.get("/e/", {"code": p.code.lower()}), f"/e/{p.code}/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/e/NOSUCHCODE/").status_code, 404)

    def test_correct_answer_never_sent_to_browser(self):
        p = Pass.objects.filter(cycle=self.tc, ticket=1).first()
        c = self.client_class()
        c.post(f"/e/{p.code}/", {"confirm": "1"})
        p.refresh_from_db()
        page = c.get(f"/e/{p.code}/1/").content.decode()
        self.assertNotIn("эталон", page)
        self.assertNotIn('"key"', page)

    def test_second_device_blocked_until_centre_allows(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        first = self.take(p, finish=False)
        other = self.client_class()
        self.assertEqual(other.get(f"/e/{p.code}/1/").status_code, 403)
        self.assertEqual(other.post(f"/e/{p.code}/", {"confirm": "1"}).status_code, 403)
        saved = dict(p.answers["sba"])
        self.client.force_login(self.director)
        self.client.post(f"/residency/cycles/{self.tc.pk}/online/", {"action": "reset", "pass": p.pk})
        r = other.get(f"/e/{p.code}/")
        self.assertRedirects(r, f"/e/{p.code}/1/", fetch_redirect_response=False)
        self.assertEqual(other.get(f"/e/{p.code}/1/").status_code, 200)
        self.assertEqual(first.get(f"/e/{p.code}/1/").status_code, 403)  # старое устройство больше не действует
        p.refresh_from_db()
        self.assertEqual(p.answers["sba"], saved)  # ответы сохранились
        self.assertTrue(AuditLog.objects.filter(description__contains="разрешено другое устройство").exists())

    def test_autosave(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        c = self.client_class()
        c.post(f"/e/{p.code}/", {"confirm": "1"})
        r = c.post(f"/e/{p.code}/1/", {"a": "C"}, headers={"X-Autosave": "1"})
        self.assertEqual(r.status_code, 204)
        p.refresh_from_db()
        self.assertEqual(len(p.answers["sba"]), 1)

    def test_window_not_open_and_closed(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        now = timezone.now()
        Cycle.objects.filter(pk=self.tc.pk).update(opens_at=now + timedelta(hours=1))
        self.assertContains(self.client.post(f"/e/{p.code}/", {"confirm": "1"}), "ещё не начался")
        Cycle.objects.filter(pk=self.tc.pk).update(opens_at=now - timedelta(hours=3), closes_at=now - timedelta(minutes=1))
        self.assertContains(self.client.get(f"/e/{p.code}/"), "закрыт")
        p.refresh_from_db()
        self.assertIsNone(p.started_at)

    def test_time_runs_out_answers_kept(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        c = self.take(p, finish=False)
        started = timezone.now() - timedelta(minutes=95)
        Pass.objects.filter(pk=p.pk).update(started_at=started)
        self.assertContains(c.get(f"/e/{p.code}/2/"), "Ответы приняты")
        p.refresh_from_db()
        self.assertEqual(p.finished_at, started + timedelta(minutes=90))
        self.assertEqual(len(Result.objects.get(cycle=self.tc, resident=p.resident).data["answers"]), 30)

    def test_expired_attempts_closed_from_centre_page(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        self.take(p, finish=False)
        Pass.objects.filter(pk=p.pk).update(started_at=timezone.now() - timedelta(hours=2))
        self.client.force_login(self.director)
        page = self.client.get(f"/residency/cycles/{self.tc.pk}/online/")
        self.assertEqual(page.context["counts"]["done"], 1)
        self.assertTrue(Result.objects.filter(cycle=self.tc, resident=p.resident).exists())


class MarkingTests(OnlineBase):
    def mark(self, user, p, task, scores, critical=False):
        self.client.force_login(user)
        data = {f"s{j}": s for j, s in enumerate(scores)}
        if critical:
            data["critical"] = "1"
        return self.client.post(f"/residency/cycles/{self.tc.pk}/marking/{p.blind}/{task}/", data)

    def test_blind_marking_completes_result(self):
        p = Pass.objects.filter(cycle=self.tc, ticket=1).first()
        self.take(p)
        self.client.force_login(self.expert)
        page = self.client.get(f"/residency/cycles/{self.tc.pk}/marking/")
        self.assertContains(page, str(p.blind))
        self.assertNotContains(page, p.resident.full_name)
        self.assertNotContains(page, p.resident.code)
        task = self.client.get(f"/residency/cycles/{self.tc.pk}/marking/{p.blind}/31/")
        self.assertContains(task, "эталон 31-1")  # эталон экзаменатор видит
        self.assertContains(task, "ответ на вопрос 0")
        self.assertNotContains(task, p.resident.full_name)
        for t, s in ((31, [15, 10]), (32, [12]), (33, [9]), (34, [6, 6])):
            self.assertEqual(self.mark(self.expert, p, t, s).status_code, 302)
        res = Result.objects.get(cycle=self.tc, resident=p.resident)
        self.assertEqual(res.data["parts"], {"cca": 25.0, "kfq": 12.0, "int": 9.0, "urg": 12.0})
        self.assertEqual(res.data["critical"], 0)
        self.client.force_login(self.director)
        ev = self.client.get(f"/residency/results/{res.pk}/").context["ev"]
        # 30 + 25 + 12 + 9 + 12 = 88 из 106 → 83,0 %; раздел V 12/16 = 75 %.
        self.assertEqual((ev["b2"]["total"], ev["b2"]["total_max"]), (88, 106))
        self.assertIsNotNone(ev["final"])

    def test_two_examiners_averaged_critical_counted_agreement(self):
        p = Pass.objects.filter(cycle=self.tc, ticket=1).first()
        self.take(p)
        for t, s in ((31, [15, 10]), (32, [12]), (33, [9]), (34, [6, 6])):
            self.mark(self.expert, p, t, s)
        self.mark(self.external, p, 31, [13, 10])
        self.mark(self.external, p, 34, [6, 6], critical=True)
        data = Result.objects.get(cycle=self.tc, resident=p.resident).data
        self.assertEqual(data["parts"]["cca"], 24.0)  # (15 + 13) / 2 + 10
        self.assertEqual((data["critical"], data["topics"]), (1, "Тема 34"))
        ag = online.agreement(self.tc)
        self.assertEqual((ag["tasks"], ag["same"], ag["diff"]), (2, 75.0, 0.5))

    def test_score_out_of_range_rejected(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        self.take(p)
        r = self.mark(self.expert, p, 34, [9, 3])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["errors"], [1])
        self.assertFalse(Mark.objects.exists())

    def test_unfinished_work_not_shown_to_examiners(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        self.take(p, finish=False)
        self.assertEqual(self.mark(self.expert, p, 31, [1, 1]).status_code, 404)

    def test_access_rights(self):
        base = f"/residency/cycles/{self.tc.pk}"
        self.assertEqual(self.client.get(f"{base}/marking/").status_code, 302)  # без входа — на страницу входа
        for u in (self.head1, self.teacher, self.rector):
            self.client.force_login(u)
            self.assertEqual(self.client.get(f"{base}/marking/").status_code, 403)
        for u in (self.expert, self.external, self.head1):
            self.client.force_login(u)
            for path in ("online", "cards", "texts"):
                self.assertEqual(self.client.get(f"{base}/{path}/").status_code, 403, (u, path))
        self.client.force_login(self.director)
        for path in ("online", "cards", "texts", "marking"):
            self.assertEqual(self.client.get(f"{base}/{path}/").status_code, 200, path)


class CycleWindowFormTests(ResidencyBase):
    def test_window_validation(self):
        self.client.force_login(self.director)
        base = {"title": "Окно", "kind": "ticket", "exam_date": "2027-04-01"}
        r = self.client.post("/residency/cycles/new/", {**base, "opens_at": "2027-04-01T10:00"})
        self.assertIn("closes_at", r.context["form"].errors)
        r = self.client.post("/residency/cycles/new/", {**base, "opens_at": "2027-04-01T10:00", "closes_at": "2027-04-01T09:00"})
        self.assertIn("closes_at", r.context["form"].errors)
        r = self.client.post("/residency/cycles/new/", {**base, "kind": "platform", "opens_at": "2027-04-01T10:00",
                                                         "closes_at": "2027-04-01T12:00"})
        self.assertIn("opens_at", r.context["form"].errors)
        r = self.client.post("/residency/cycles/new/", {**base, "opens_at": "2027-04-01T10:00", "closes_at": "2027-04-01T13:00",
                                                         "duration": "120"})
        self.assertEqual(r.status_code, 302)
        c = Cycle.objects.get(title="Окно")
        self.assertEqual((timezone.localtime(c.opens_at).hour, c.duration), (10, 120))


class IssueFilterTests(OnlineBase):
    def test_demo_residents_and_year_filter(self):
        from residency.models import Resident

        Pass.objects.all().delete()
        Resident.objects.filter(code="T0").update(code="DEMO-R99")
        Resident.objects.filter(code="T1").update(year=2)
        self.assertEqual(online.issue(self.tc, year=2), 1)  # только T1
        self.assertEqual(online.issue(self.tc), 4)  # остальные, кроме демо-ординатора
        self.assertFalse(Pass.objects.filter(resident__code="DEMO-R99").exists())
        demo = Cycle.objects.create(title="Билеты", kind=Cycle.Kind.TICKET, exam_date=self.tc.exam_date, is_demo=True)
        for k in TicketKey.objects.filter(cycle=self.tc):
            k.pk, k.cycle = None, demo
            k.save()
        self.assertEqual(online.issue(demo), 6)


class AutoScoreAndKeyFixTests(OnlineBase):
    """Тесты (SBA) проверяются автоматически по ключу; Центр видит баллы сразу и может поправить букву ключа вручную."""

    def test_online_page_shows_test_score_right_away(self):
        good, bad = list(Pass.objects.filter(cycle=self.tc)[:2])
        self.take(good)
        self.take(bad, right=False)
        self.client.force_login(self.director)
        page = self.client.get(f"/residency/cycles/{self.tc.pk}/online/")
        self.assertContains(page, "Тесты (авто)")
        self.assertContains(page, "30 / 30")
        self.assertContains(page, "0 / 30")

    def test_manual_key_fix_rescores_and_is_logged(self):
        p = Pass.objects.filter(cycle=self.tc).first()
        self.take(p)
        k = online.key_of(p)
        url = f"/residency/cycles/{self.tc.pk}/keys/{k.pk}/edit/"
        old = k.items[0]["key"]
        new = "A" if old != "A" else "B"
        self.client.force_login(self.director)
        self.assertContains(self.client.get(url), "Вымышленное условие задания 1?")
        data = {f"k{i}": it["key"] for i, it in enumerate(k.items)}
        data["k0"] = new
        self.assertEqual(self.client.post(url, data).status_code, 302)
        k.refresh_from_db()
        self.assertEqual(k.items[0]["key"], new)
        self.assertTrue(AuditLog.objects.filter(description__contains=f"задание 1: {old} → {new}").exists())
        self.assertContains(self.client.get(f"/residency/cycles/{self.tc.pk}/online/"), "29 / 30")
        # Неверная буква — ключ не меняется целиком.
        data["k1"] = "Z"
        self.assertEqual(self.client.post(url, data).status_code, 200)
        k.refresh_from_db()
        self.assertEqual(k.items[1]["key"], online.key_of(p).items[1]["key"])
        self.assertNotEqual(k.items[1]["key"], "Z")

    def test_key_fix_only_for_center(self):
        k = TicketKey.objects.filter(cycle=self.tc).first()
        self.client.force_login(self.expert)
        r = self.client.get(f"/residency/cycles/{self.tc.pk}/keys/{k.pk}/edit/")
        self.assertIn(r.status_code, (302, 403))
