"""Экзамен по частям: билеты направления из банка Центра одной кнопкой, вход ординатора по коду аудитории и выбору
себя из списка (кафедра, год, ФИО) — без карточек; Google Forms как запасной вариант. Все данные вымышленные."""

from datetime import timedelta
from django.utils import timezone

from core.models import AuditLog
from residency import bank, online
from residency.models import Cycle, Pass, Resident, TicketKey
from residency.tests import ResidencyBase


class RoomBase(ResidencyBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        now = timezone.now()
        cls.sc = Cycle.objects.create(title="Хирургия, поток 1", kind=Cycle.Kind.TICKET, exam_date=now.date(),
                                      opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=3), duration=150,
                                      entry_code="QW7KP2")
        bank.load(cls.sc, "surgery")
        for i in range(4):
            Resident.objects.create(code=f"S{i + 2}", full_name=f"Хирург {i + 2}", org_unit=cls.dep2, specialty="Хирургия",
                                    direction="surgery", year=2)

    def enter(self, code="qw7kp2"):
        return self.client.post("/e/room/", {"room": code})


class BankLoadTests(RoomBase):
    def test_bank_gives_all_tickets_with_texts(self):
        keys = TicketKey.objects.filter(cycle=self.sc).order_by("number")
        self.assertEqual([k.number for k in keys], bank.numbers("surgery"))
        self.assertTrue(all(len(k.questions) == len(k.items) == 30 and len(k.tasks) == 11 for k in keys))
        self.assertEqual(len(online.ready_keys(self.sc)), 3)

    def test_button_for_centre_only_and_logged(self):
        c = Cycle.objects.create(title="Акушерство, поток", kind=Cycle.Kind.TICKET, exam_date=self.sc.exam_date)
        self.client.force_login(self.head1)
        self.assertEqual(self.client.post(f"/residency/cycles/{c.pk}/bank/", {"direction": "obgyn"}).status_code, 403)
        self.client.force_login(self.director)
        r = self.client.post(f"/residency/cycles/{c.pk}/bank/", {"direction": "obgyn"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.keys.filter(direction="obgyn").count(), 3)
        self.assertTrue(AuditLog.objects.filter(description__contains="билеты из банка Центра (obgyn").exists())

    def test_not_replaced_after_exam_started(self):
        # Ординатор уже пишет — замена билетов изменила бы проверку его ответов.
        p = online.issue_one(self.sc, Resident.objects.get(code="S0"))
        online.start(p, online.key_of(p))
        self.client.force_login(self.director)
        self.client.post(f"/residency/cycles/{self.sc.pk}/bank/", {"direction": "surgery"})
        self.assertFalse(AuditLog.objects.filter(description__contains="билеты из банка Центра (surgery").exists())


class RoomEntryTests(RoomBase):
    def test_resident_picks_self_and_gets_ticket(self):
        self.assertEqual(self.enter().status_code, 302)
        page = self.client.get("/e/room/", {"dept": self.dep2.pk, "year": 2})
        self.assertContains(page, "Хирург 2")
        self.assertNotContains(page, "Терапевт 0")  # другое направление — билетов нет в этом потоке
        s2 = Resident.objects.get(code="S2")
        r = self.client.post("/e/room/", {"resident": s2.pk})
        p = Pass.objects.get(cycle=self.sc, resident=s2)
        self.assertRedirects(r, f"/e/{p.code}/", fetch_redirect_response=False)
        self.assertIn(p.ticket, bank.numbers("surgery"))
        self.client.post("/e/room/", {"resident": s2.pk})
        self.assertEqual(Pass.objects.filter(cycle=self.sc, resident=s2).count(), 1)  # повторный выбор — тот же билет

    def test_wrong_code_or_closed_window(self):
        r = self.enter("NOPE00")
        self.assertContains(r, "Код аудитории неверный")
        self.assertNotContains(self.client.get("/e/room/", {"dept": self.dep2.pk}), "Хирург 2")
        Cycle.objects.filter(pk=self.sc.pk).update(closes_at=timezone.now() - timedelta(minutes=1))
        self.assertContains(self.enter(), "Код аудитории неверный")

    def test_without_room_or_other_direction_refused(self):
        t0 = Resident.objects.get(code="T0")
        self.assertEqual(self.client.post("/e/room/", {"resident": t0.pk}).status_code, 403)
        self.enter()
        self.assertEqual(self.client.post("/e/room/", {"resident": t0.pk}).status_code, 403)
        self.assertFalse(Pass.objects.filter(resident=t0).exists())

    def test_finished_resident_not_listed(self):
        p = online.issue_one(self.sc, Resident.objects.get(code="S3"))
        online.start(p, online.key_of(p))
        online.finish(p)
        self.enter()
        page = self.client.get("/e/room/", {"dept": self.dep2.pk, "year": 2})
        self.assertNotContains(page, "Хирург 3")
        self.assertContains(page, "Хирург 4")

    def test_tickets_spread_evenly(self):
        people = list(Resident.objects.filter(direction="surgery"))  # 6 хирургов, 3 билета
        tickets = sorted(online.issue_one(self.sc, r).ticket for r in people)
        self.assertEqual(tickets, [1, 1, 2, 2, 3, 3])

    def test_self_entry_code_generated_in_cycle_form(self):
        self.client.force_login(self.director)
        now = timezone.localtime()
        r = self.client.post("/residency/cycles/new/", {
            "title": "Хирургия, поток 2", "kind": "ticket", "exam_date": now.date().isoformat(),
            "opens_at": now.strftime("%Y-%m-%dT%H:%M"), "closes_at": (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
            "duration": 150, "self_entry": "on"})
        self.assertEqual(r.status_code, 302)
        c = Cycle.objects.get(title="Хирургия, поток 2")
        self.assertEqual(len(c.entry_code), 6)
        self.assertNotEqual(c.entry_code, self.sc.entry_code)


class GoogleFormsExportTests(RoomBase):
    def test_script_makes_one_quiz_per_ticket(self):
        self.client.force_login(self.director)
        r = self.client.get(f"/residency/cycles/{self.sc.pk}/gforms.gs")
        self.assertEqual(r.status_code, 200)
        text = r.content.decode("utf-8")
        self.assertEqual(text.count("FormApp.create("), 1)  # одна функция, цикл по билетам
        self.assertIn("setIsQuiz(true)", text)
        self.assertIn(bank.ticket("surgery", 1)["questions"][0]["stem"][:40], text)
        self.assertEqual(text.count('"key":'), 30 * len(bank.numbers("surgery")))
        self.assertIn("Кафедра хирургии", text)  # список кафедр для выбора в форме
        self.client.force_login(self.head1)
        self.assertEqual(self.client.get(f"/residency/cycles/{self.sc.pk}/gforms.gs").status_code, 403)
