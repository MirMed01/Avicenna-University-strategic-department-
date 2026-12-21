"""Демо-учётные записи для показа (только в режиме разработки).

Пароль не хранится в репозитории: берётся из KANON_DEMO_PASSWORD или создаётся случайно,
печатается в терминал и записывается в .demo-logins.txt (файл не попадает в git).
"""

import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Role, RoleAssignment, User
from org.models import OrgUnit

DEMO = [
    ("director@demo.local", "Директор Центра", Role.DIRECTOR, "university"),
    ("rector@demo.local", "Ректор", Role.RECTOR, "university"),
    ("dean@demo.local", "Декан медицинского факультета", Role.DEAN, "faculty"),
    ("head@demo.local", "Заведующий кафедрой", Role.HEAD, "department"),
    ("teacher@demo.local", "Преподаватель", Role.TEACHER, "department"),
    ("expert@demo.local", "Экзаменатор", Role.EXPERT, "university"),
]


class Command(BaseCommand):
    help = "Создать демо-учётные записи для показа (при KANON_DEBUG=1 или на демо-сайте KANON_DEMO_SITE=1)"

    def handle(self, *args, **opts):
        import os

        demo_site = getattr(settings, "KANON_DEMO_SITE", False)
        if not (settings.DEBUG or demo_site):
            raise CommandError("Демо-записи создаются только в режиме разработки (KANON_DEBUG=1) или на демо-сайте (KANON_DEMO_SITE=1).")
        if demo_site and not settings.DEBUG and len(os.environ.get("KANON_DEMO_PASSWORD", "")) < 12:
            # Демо-сайт открыт в интернете: пароль задаёт владелец в настройках Vercel, не короче 12 символов.
            raise CommandError("На демо-сайте задайте переменную KANON_DEMO_PASSWORD (не короче 12 символов).")
        password = os.environ.get("KANON_DEMO_PASSWORD") or secrets.token_urlsafe(9)
        uni = OrgUnit.objects.filter(kind=OrgUnit.Kind.UNIVERSITY).first()
        if not uni:
            raise CommandError("Сначала выполните load_initial_data.")
        self.strip_labels()
        faculty = uni.children.filter(kind=OrgUnit.Kind.FACULTY).order_by("order", "name").first()
        department = faculty.children.filter(kind=OrgUnit.Kind.DEPARTMENT).order_by("order", "name").first()
        units = {"university": uni, "faculty": faculty, "department": department}
        lines = []
        for email, name, role, unit_key in DEMO:
            u, _ = User.objects.get_or_create(email=email, defaults={"full_name": name})
            u.is_active = True
            u.is_staff = u.is_superuser = role == Role.DIRECTOR  # директору демо — доступ и к /admin/
            u.set_password(password)
            u.save()
            RoleAssignment.objects.get_or_create(user=u, role=role, org_unit=units[unit_key])
            lines.append(f"{Role(role).label:<22} {email}")
        text = "Демо-входы «Канона» (пароль у всех один):\n" + "\n".join(lines) + f"\nПароль: {password}\n"
        if settings.DEBUG:  # на демо-сайте пароль знает владелец (он его задал) — в файл и в журнал сборки не пишем
            (settings.BASE_DIR / ".demo-logins.txt").write_text(text, encoding="utf-8")
        else:
            text = text.replace(f"Пароль: {password}", "Пароль: тот, что задан в KANON_DEMO_PASSWORD")
        self.demo_inspection(department)
        self.demo_campaign(department)
        self.demo_residency(faculty, department)
        self.stdout.write(text)

    def strip_labels(self):
        """Владелец 21.12.2026: надпись «демо» в программе не нужна — убрать её из уже созданных записей примера.
        Учебные циклы отличаются флагом is_demo, вымышленные ординаторы — кодом DEMO-…"""
        from feedback.models import Campaign
        from inspections.models import Inspection
        from norms.models import Indicator
        from residency.models import Cycle, Resident, TicketKey

        def clean(text):
            return text.replace(" (демо, открыт)", "").replace(" (демо)", "")

        for c in Cycle.objects.filter(title__contains="(демо"):
            c.title, c.is_demo = clean(c.title), True
            c.note = c.note.replace("Демо: ", "Учебный пример: ").replace("— демо.", "— учебный пример.")
            c.save(update_fields=["title", "is_demo", "note"])
        for model, field in ((User, "full_name"), (Resident, "full_name"), (Resident, "curator"), (Inspection, "title"),
                             (Campaign, "title")):
            for obj in model.objects.filter(**{f"{field}__contains": "(демо"}):
                setattr(obj, field, clean(getattr(obj, field)))
                obj.save(update_fields=[field])
        Indicator.objects.filter(note="Демо-порог для показа — не утверждён Центром.").update(
            note="Порог для показа — не утверждён Центром.")
        TicketKey.objects.filter(source="демо").update(source="учебный пример")

    def demo_residency(self, faculty, department):
        """Ординатура (IMCA): вымышленные ординаторы трёх кафедр и пилотный цикл с результатами — чтобы были видны
        профиль, групповой отчёт и скрытие малых групп. Повторный запуск ничего не дублирует."""
        import random
        from datetime import date

        from residency.labels import SECTIONS
        from residency.models import Cycle, Resident, Result

        deps = OrgUnit.objects.filter(kind=OrgUnit.Kind.DEPARTMENT, is_active=True).order_by("order", "name")

        def find(word):  # кафедра по профилю, чтобы терапевты не оказались на кафедре рентгенологии
            return deps.filter(name__icontains=word).first() or department
        plan = [(find("внутренних болезней №1"), "therapy", "Кардиология", 8), (find("общей хирургии №1"), "surgery", "Общая хирургия", 6),
                (find("детских болезней №1"), "pediatrics", "Неонатология", 4),
                (find("акушерства и гинекологии №1"), "obgyn", "Акушерство и гинекология", 4)]
        cycle, _ = Cycle.objects.get_or_create(title="Пилотный цикл IMCA", defaults={"is_demo": True, 
            "exam_date": date(2027, 3, 15), "note": "Учебный пример: баллы вымышленные, стандарты — предварительные ориентиры."})
        rnd, n = random.Random(7), 0
        for unit, direction, specialty, count in plan:
            for i in range(count):
                n += 1
                r, _ = Resident.objects.get_or_create(code=f"DEMO-R{n:02d}", defaults={
                    "full_name": f"Ординатор {n:02d}", "org_unit": unit, "specialty": specialty,
                    "year": 1 + n % 2, "direction": direction, "curator": "Куратор"})
                skill = rnd.uniform(0.45, 0.92)

                def got(mx, k=skill):
                    return round(min(mx, max(0, rnd.gauss(k * mx, mx * 0.08))) * 2) / 2

                def p(k=skill):
                    return round(min(100, max(0, rnd.gauss(k * 100, 9))))
                data = {"lang": "ru" if n % 3 else "tg",
                        "b1": {"sba": [got(50), 50], "tasks": [got(20), 20], "kfq": [got(20), 20], "case": [got(6), 6],
                               "safety": p(), "critical": rnd.choice([0, 0, 0, 1, 2, 3]) if skill < 0.7 else 0},
                        "b2": {"sba": [got(40), 40], "tasks": [got(20), 20], "kfq": [got(20), 20], "case": [got(6), 6],
                               "safety": p(), "critical": rnd.choice([0, 0, 1]) if skill < 0.7 else 0},
                        "dirs": {f"d{i}": p() for i in range(1, 9)}, "stages": {f"e{i}": p() for i in range(1, 6)},
                        "crit": {f"k{i}": p() for i in range(1, 8)},
                        "topics": "неотложные состояния; дозы у пожилых" if skill < 0.6 else ""}
                res, _ = Result.objects.get_or_create(cycle=cycle, resident=r, defaults={"data": data})
                if "sections" not in res.data:  # разделы Блока II добавлены позже — дописываем и в уже созданные
                    srnd = random.Random(1000 + n)
                    res.data["sections"] = {k: round(min(100, max(0, srnd.gauss(skill * 100, 10))))
                                            for k in SECTIONS[r.direction]}
                    res.save(update_fields=["data"])
        self.demo_tickets()
        self.demo_online()

    def demo_online(self):
        """Пробный экзамен в системе по учебному банку заданий IMCA (residency/bank: настоящие клинические задания с
        источниками, 4 направления). Часть демо-ординаторов уже написала, часть работ проверена экзаменатором,
        у остальных — неиспользованные коды (карточки с QR; билет можно пройти самому). Повторный запуск обновляет
        тексты из банка, ответы и оценки сохраняются."""
        import random
        from datetime import datetime, timedelta

        from django.utils import timezone

        from residency import bank, online
        from residency.models import Cycle

        Cycle.objects.filter(title="Экзамен в системе (демо)").delete()  # прежний цикл с вымышленными текстами
        # В банке появились новые параллельные билеты — демо-цикл собирается заново, чтобы коды разошлись по всем билетам.
        want = {(d, n) for d in bank.DIRECTIONS for n in bank.numbers(d)}
        old = Cycle.objects.filter(title="Пробный экзамен IMCA").first()
        if old and set(old.keys.values_list("direction", "number")) != want:
            old.delete()
        tz = timezone.get_current_timezone()
        cycle, created = Cycle.objects.get_or_create(title="Пробный экзамен IMCA", defaults={"is_demo": True,
            "kind": Cycle.Kind.TICKET, "exam_date": datetime(2027, 5, 20).date(),
            "opens_at": datetime(2026, 12, 1, 8, 0, tzinfo=tz), "closes_at": datetime(2027, 12, 31, 18, 0, tzinfo=tz),
            "duration": 150, "note": "Банк заданий Центра IMCA: параллельные билеты с источниками (docs/БАНК_ЗАДАНИЙ.md). "
                                     "Ординаторы и их ответы — учебный пример. Код с карточки можно пройти."})
        for d in bank.DIRECTIONS:
            bank.load(cycle, d)
        if not cycle.entry_code:  # вход по списку в демо: код аудитории известен всем, кому показывают демо
            cycle.entry_code = "DEMO26"
            cycle.save(update_fields=["entry_code"])
        if not created:
            return
        online.issue(cycle)
        examiner = User.objects.get(email="expert@demo.local")
        rnd = random.Random(7)
        start = datetime(2026, 12, 2, 9, 0, tzinfo=tz)
        for i, p in enumerate(cycle.passes.select_related("resident").order_by("blind")):
            if i % 3 == 2:
                continue  # неиспользованный код: можно пройти билет самому
            k = online.key_of(p)
            online.start(p, k)
            skill = rnd.uniform(0.45, 0.92)
            p.answers = {"sba": {str(j): (it["key"] if rnd.random() < skill else rnd.choice("ABCD"))
                                 for j, it in enumerate(k.items)},
                         "open": {str(t["n"]): ["Ответ ординатора (условный)." for _ in t["questions"]]
                                  for t in k.tasks}}
            p.started_at = start + timedelta(minutes=i)
            p.save(update_fields=["answers", "started_at"])
            online.finish(p, p.started_at + timedelta(minutes=rnd.randint(80, 140)))
            if i % 3 == 0:  # работа проверена экзаменатором; остальные ждут проверки
                for t in k.tasks:
                    scores = [min(2, max(0, round(rnd.gauss(skill * 2, 0.6)))) for _ in t["questions"]]
                    online.save_mark(p, t, examiner, scores, t["part"] == "urg" and skill < 0.55)

    def demo_tickets(self):
        """Цикл в формате экзаменационных билетов: вымышленные ключи (только буквы и коды разделов) и ответы,
        чтобы были видны профиль по билету и анализ заданий. Настоящие ключи комиссии в демо не попадают."""
        import random
        from datetime import date

        from residency.models import Cycle, Resident, Result, TicketKey

        cycle, created = Cycle.objects.get_or_create(title="Билеты IMCA, пилот", defaults={"is_demo": True, 
            "kind": Cycle.Kind.TICKET, "exam_date": date(2027, 5, 20),
            "note": "Учебный пример: ключи и ответы вымышленные; разделы спецификации — условные."})
        if not created:
            return
        specs = {"therapy": ({"КАР": "Сердечно-сосудистые заболевания", "ДЫХ": "Органы дыхания", "ГАС": "Органы пищеварения",
                              "НЕФ": "Почки", "ЭНД": "Эндокринология", "НСТ": "Неотложные состояния"},
                             {"cca": 30, "kfq": 18, "int": 18, "urg": 16}),
                 "surgery": ({"ОЖ": "Острый живот", "ЖП": "Желчные пути и поджелудочная железа", "ТРА": "Травма",
                              "ИНФ": "Хирургическая инфекция", "НСТ": "Неотложные состояния"},
                             {"cca": 30, "kfq": 18, "int": 18, "urg": 16})}
        rnd = random.Random(42)
        keys = {}
        for direction, (codes, maxima) in specs.items():
            order = [c for c in codes for _ in range(6)][:30]
            for number in (1,):  # один билет на направление: иначе на билет приходится 3–4 ответа
                items = [{"bank": rnd.randint(1, 60), "code": order[j], "level": "СР" if j % 4 == 3 else "Б",
                          "key": rnd.choice("ABCD")} for j in range(30)]
                keys[(direction, number)] = TicketKey.objects.create(
                    cycle=cycle, direction=direction, number=number, items=items, maxima=maxima, codes=codes,
                    source="учебный пример")
        for i, r in enumerate(Resident.objects.filter(code__startswith="DEMO-R", direction__in=specs).order_by("code")):
            k = keys[(r.direction, 1)]
            skill = rnd.uniform(0.45, 0.92)
            answers = []
            for j, it in enumerate(k.items):
                if j == 7:  # «ошибка в ключе»: сильные выбирают другой вариант — анализ должен это показать
                    answers.append(it["key"] if skill < 0.6 else "ABCD"[("ABCD".index(it["key"]) + 1) % 4])
                elif rnd.random() < skill * (0.8 if it["level"] == "СР" else 1.05):
                    answers.append(it["key"])
                else:
                    wrong = [x for x in "ABCD" if x != it["key"]]
                    answers.append(rnd.choices(wrong, weights=[6, 3, 1])[0])  # третий неверный вариант выбирают редко
            parts = {p: round(min(m, max(0, rnd.gauss(skill * m, m * 0.1)))) for p, m in k.maxima.items()}
            Result.objects.create(cycle=cycle, resident=r, data={
                "ticket": k.number, "answers": answers, "parts": parts,
                "critical": rnd.choice([0, 0, 1, 3]) if skill < 0.65 else 0,
                "topics": "неотложные состояния" if skill < 0.6 else ""})

    # Демо-пороги: только для показа, только если порог ещё не задан, с явной пометкой.
    DEMO_THRESHOLDS = {"ГО-1": (40, 50, 60), "ГО-2": (90, 95, 100), "ГО-3": (85, 90, 95), "ГО-4": (40, 50, 60),
                       "ГО-5": (15, 20, 30), "ГО-6": (15, 20, 30), "ОСКЭ-1": (70, 85, 100), "ОСКЭ-2": (50, 65, 80),
                       "ПЗ-1": (50, 65, 80), "СТ-1": (50, 65, 80)}
    DEMO_ANSWERS = {
        "annual-report": [{"ppc_total": "40", "ppc_degree": "18", "ppc_dsc": "4", "ppc_young": "11", "ppc_trained": "9",
                           "hours_plan": "12000", "hours_fact": "11800", "st_total": "520", "st_passed": "497",
                           "st_good": "301", "um_published": "3", "um_tests": "yes", "um_interactive": "yes",
                           "um_diaries": "no", "sci_pubs": "14", "sci_scopus": "1"}],
        "osce-readiness": [{"o_stations": "yes", "o_examiners": "yes", "o_sheet": "yes", "o_tasks": "yes", "o_month": "no",
                            "o_instr": "yes", "o_sp": "no", "o_order": "yes", "o_equip": "yes", "o_signal": "yes",
                            "o_check": "yes", "o_collect": "yes", "o_sum": "yes", "o_debrief": "no"}],
        "class-visit": [{"v_goals": "4", "v_clinic": "5", "v_active": "2", "v_engage": "3", "v_feedback": "2",
                         "v_assess": "4", "v_time": "4", "v_equip": "3"},
                        {"v_goals": "5", "v_clinic": "4", "v_active": "3", "v_engage": "3", "v_feedback": "3",
                         "v_assess": "4", "v_time": "5", "v_equip": "4"}],
    }

    def demo_inspection(self, department):
        from inspections.models import Answer, Inspection, Task, calculate
        from instruments.models import Instrument
        from instruments.scoring import parse
        from norms.models import Indicator

        for code, (w, m, h) in self.DEMO_THRESHOLDS.items():
            Indicator.objects.filter(code=code, threshold_medium__isnull=True).update(
                threshold_weak=w, threshold_medium=m, threshold_high=h,
                note="Порог для показа — не утверждён Центром.")
        if Inspection.objects.filter(title="Плановая проверка кафедры").exists():
            return
        expert = User.objects.get(email="director@demo.local")
        insp = Inspection.objects.create(title="Плановая проверка кафедры", org_unit=department,
                                         lead_expert=expert, state=Inspection.State.COLLECTING, created_by=expert,
                                         note="Пример для показа: данные вымышлены.")
        for code, fillings in self.DEMO_ANSWERS.items():
            version = Instrument.objects.get(code=code).current_version()
            items = {i.code: i for i in version.items()}
            for n, answers in enumerate(fillings, 1):
                task = Task.objects.create(inspection=insp, version=version, label=f"посещение {n}" if len(fillings) > 1 else "",
                                           status=Task.Status.SUBMITTED, filled_by=expert)
                for c, raw in answers.items():
                    a = Answer(task=task, item=items[c])
                    a.set_value(parse(items[c], raw))
                    a.save()
        calculate(insp)
        insp.state = Inspection.State.REVIEW
        insp.save()

    DEMO_VOTES = [
        ("4", "5", "3", "3", "4", "5", "4", "yes", "Больше практики у постели больного"),
        ("5", "4", "2", "3", "5", "5", "5", "yes", ""),
        ("3", "4", "2", "2", "3", "4", "3", "no", "Не хватает разбора ошибок после занятия"),
        ("4", "4", "3", "4", "4", "5", "4", "yes", ""),
        ("5", "5", "4", "4", "5", "5", "5", "yes", "Всё понравилось"),
        ("4", "3", "2", "3", "4", "4", "4", "yes", "Больше симуляций"),
        ("3", "4", "3", "2", "3", "4", "2", "no", ""),
    ]

    def demo_campaign(self, department):
        from datetime import timedelta

        from django.utils import timezone

        from feedback.models import Campaign, TextAnswer
        from feedback.voting import submit, validate
        from instruments.models import Instrument

        if Campaign.objects.filter(title="Опрос студентов 3 курса").exists():
            return
        version = Instrument.objects.get(code="student-teaching").current_version()
        c = Campaign.objects.create(title="Опрос студентов 3 курса", version=version, org_unit=department,
                                    label="3 курс, лечебный факультет", closes_on=timezone.localdate() + timedelta(days=30),
                                    created_by=User.objects.get(email="director@demo.local"))
        c.add_codes(25)
        items = list(version.items())
        for vote, code in zip(self.DEMO_VOTES, c.codes.all()):
            answers, errors = validate(c, {f"i{it.pk}": v for it, v in zip(items, vote)})
            submit(code.code, answers)
        TextAnswer.objects.filter(campaign=c).exclude(text="Всё понравилось").update(decision=TextAnswer.Decision.PUBLIC)
        # Итоги видны только после закрытия приёма — демо-опрос закрыт; для пробы студента — второй, открытый опрос.
        Campaign.objects.filter(pk=c.pk).update(is_open=False)
        trial = Campaign.objects.create(title="Опрос студентов 1 курса — попробуйте ответить", version=version,
                                        org_unit=department, closes_on=timezone.localdate() + timedelta(days=30),
                                        created_by=c.created_by)
        trial.add_codes(25)
