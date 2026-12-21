"""Экзамен по билетам прямо в системе: личные одноразовые коды (QR), окно экзамена, таймер, ответы, слепая проверка
открытых заданий экзаменаторами. Результат пишется в обычный Result цикла — дальше работают профиль, групповой
отчёт и анализ заданий.

Защита: код действует только в окне экзамена; после «Начать» билет привязан к устройству (метка в cookie, в базе —
только её хеш); верные ответы в браузер не передаются; порядок заданий SBA и вариантов перемешан для каждого.
"""

import hashlib
import random
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from feedback.models import new_code

from .models import Mark, Pass, Resident, Result, TicketKey


def ready_keys(cycle):
    """Ключи билетов, по которым можно проводить экзамен в системе: загружены тексты заданий SBA."""
    return [k for k in cycle.keys.all() if k.questions and len(k.questions) == len(k.items)]


def device_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


DEMO_PREFIX = "DEMO-"  # коды вымышленных ординаторов демо-сайта (setup_demo)


def issue(cycle, year=None):
    """Выдать коды обучающимся ординаторам направлений, по которым готовы билеты (year — только этот год обучения).
    Билеты распределяются поровну и случайно (соседи получают разные билеты). Уже выданные коды не меняются.
    Вымышленные ординаторы учебного примера на одном сервере с настоящими получают коды только в учебном цикле. Возвращает число новых."""
    by_dir = {}
    for k in ready_keys(cycle):
        by_dir.setdefault(k.direction, []).append(k.number)
    have = set(cycle.passes.values_list("resident_id", flat=True))
    used = set(cycle.passes.values_list("blind", flat=True))
    rnd = random.SystemRandom()
    made = 0
    with transaction.atomic():
        for direction, numbers in by_dir.items():
            people = Resident.objects.filter(direction=direction, is_active=True).exclude(pk__in=have)
            if year:
                people = people.filter(year=year)
            if not cycle.is_demo:
                people = people.exclude(code__startswith=DEMO_PREFIX)
            people = list(people)
            rnd.shuffle(people)
            bag = []
            for r in people:
                if not bag:
                    bag = numbers[:]
                    rnd.shuffle(bag)
                blind = rnd.randint(1000, 9999)
                while blind in used:
                    blind = rnd.randint(1000, 9999)
                used.add(blind)
                Pass.objects.create(cycle=cycle, resident=r, ticket=bag.pop(), code=new_code(), blind=blind)
                made += 1
    return made


def issue_one(cycle, resident):
    """Допуск одному ординатору — при входе по списку (код аудитории). Уже выданный возвращается прежним; новый получает
    наименее занятый билет своего направления (поровну, случайно среди равных). None — билетов направления нет."""
    from collections import Counter

    from django.db import IntegrityError

    p = cycle.passes.filter(resident=resident).first()
    if p:
        return p
    numbers = sorted(k.number for k in ready_keys(cycle) if k.direction == resident.direction)
    if not numbers:
        return None
    used = Counter(cycle.passes.filter(resident__direction=resident.direction).values_list("ticket", flat=True))
    low = min(used[n] for n in numbers)
    rnd = random.SystemRandom()
    taken = set(cycle.passes.values_list("blind", flat=True))
    blind = rnd.randint(1000, 9999)
    while blind in taken:
        blind = rnd.randint(1000, 9999)
    try:
        with transaction.atomic():
            return Pass.objects.create(cycle=cycle, resident=resident, ticket=rnd.choice([n for n in numbers if used[n] == low]),
                                       code=new_code(), blind=blind)
    except IntegrityError:  # тот же ординатор нажал дважды одновременно
        return cycle.passes.get(resident=resident)


def key_of(p):
    return TicketKey.objects.filter(cycle=p.cycle, direction=p.resident.direction, number=p.ticket).first()


def deadline(p):
    """Когда истекает время ординатора: начало + длительность, но не позже конца окна экзамена."""
    ends = [t for t in (p.cycle.closes_at,) if t]
    if p.started_at and p.cycle.duration:
        ends.append(p.started_at + timedelta(minutes=p.cycle.duration))
    return min(ends) if ends else None


def state(p, now=None):
    """not_open — экзамен ещё не начался или не назначен; closed — окно закрыто, а ординатор не начинал;
    ready — можно начинать; running — идёт; done — завершён."""
    now = now or timezone.now()
    if p.finished_at:
        return "done"
    if p.started_at:
        end = deadline(p)
        return "done" if end and now >= end else "running"
    c = p.cycle
    if not c.opens_at or now < c.opens_at:
        return "not_open"
    if c.closes_at and now >= c.closes_at:
        return "closed"
    return "ready"


def start(p, key):
    """«Начать»: время, привязка к устройству, порядок заданий и вариантов. Возвращает метку устройства для cookie."""
    rnd = random.SystemRandom()
    order = list(range(len(key.questions)))
    rnd.shuffle(order)
    options = []
    for q in key.questions:
        letters = sorted(q["options"])
        rnd.shuffle(letters)
        options.append(letters)
    token = secrets.token_urlsafe(24)
    p.started_at = p.last_seen_at = timezone.now()
    p.device = device_hash(token)
    p.order = {"q": order, "o": options}
    p.answers = {"sba": {}, "open": {}}
    p.save(update_fields=["started_at", "last_seen_at", "device", "order", "answers"])
    return token


def rebind(p):
    """Новое устройство после разрешения Центра: порядок заданий и ответы остаются прежними."""
    token = secrets.token_urlsafe(24)
    p.device = device_hash(token)
    p.save(update_fields=["device"])
    return token


def items(p, key):
    """Задания в порядке показа: [("sba", индекс в ключе) …, ("open", индекс задания) …]."""
    return [("sba", i) for i in p.order.get("q", [])] + [("open", j) for j in range(len(key.tasks))]


def answered(p, key):
    sba = p.answers.get("sba") or {}
    open_ = p.answers.get("open") or {}
    out = []
    for kind, i in items(p, key):
        if kind == "sba":
            out.append(str(i) in sba)
        else:
            out.append(any(a.strip() for a in open_.get(str(key.tasks[i]["n"]), [])))
    return out


def save_sba(p, i, shown_letter):
    """Ответ показан буквой на экране; хранится исходная буква из билета (её проверяет ключ)."""
    letters = p.order["o"][i]
    pos = "ABCDE".find(shown_letter)
    sba = p.answers.setdefault("sba", {})
    if 0 <= pos < len(letters):
        sba[str(i)] = letters[pos]
    else:
        sba.pop(str(i), None)


def save_open(p, task, texts):
    p.answers.setdefault("open", {})[str(task["n"])] = [t[:5000] for t in texts]


def finish(p, now=None):
    """Завершить попытку (сам ординатор, истечение времени или Центр) и записать результат цикла."""
    if p.finished_at:
        return
    p.finished_at = min(now or timezone.now(), deadline(p) or timezone.now())
    p.save(update_fields=["finished_at"])
    sync_result(p)


def expire(cycle):
    """Завершить попытки, у которых истекло время (ординатор закрыл телефон и не нажал «Завершить»)."""
    now = timezone.now()
    for p in cycle.passes.filter(started_at__isnull=False, finished_at__isnull=True).select_related("cycle"):
        end = deadline(p)
        if end and now >= end:
            finish(p, end)


def open_scores(p, key):
    """Баллы открытых разделов по оценкам экзаменаторов: по вопросу — среднее оценок экзаменаторов, проверивших
    задание. Пока хотя бы одно задание не проверено — None (итог посчитать нельзя). Критическая ошибка засчитывается,
    если её отметил хотя бы один экзаменатор (осторожная сторона)."""
    marks = {}
    for m in p.marks.all():
        marks.setdefault(m.task, []).append(m)
    parts, critical, topics = {}, 0, []
    for task in key.tasks:
        ms = marks.get(task["n"])
        if not ms:
            return None
        nq = len(task["questions"])
        per_q = [sum(float(m.scores[i]) for m in ms if i < len(m.scores)) / len(ms) for i in range(nq)]
        parts[task["part"]] = parts.get(task["part"], 0.0) + sum(per_q)
        if any(m.critical for m in ms):
            critical += 1
            topics.append((key.refs.get(str(task["n"])) or {}).get("title") or str(task["n"]))
    return {"parts": {k: round(v, 2) for k, v in parts.items()}, "critical": critical, "topics": "; ".join(topics)}


def sync_result(p):
    """Перенести ответы и оценки в Result цикла (его читают расчёт, профиль, отчёт и анализ заданий)."""
    key = key_of(p)
    if key is None or not p.finished_at:
        return None
    sba = p.answers.get("sba") or {}
    data = {"ticket": p.ticket, "answers": [sba.get(str(i), "") for i in range(len(key.items))], "online": True}
    scores = open_scores(p, key) if key.tasks else None
    if scores:
        data.update(scores)
    r, _ = Result.objects.update_or_create(cycle=p.cycle, resident=p.resident, defaults={"data": data})
    return r


def save_mark(p, task, examiner, scores, critical):
    Mark.objects.update_or_create(exam_pass=p, task=task["n"], examiner=examiner,
                                  defaults={"scores": scores, "critical": critical})
    sync_result(p)


def agreement(cycle):
    """Совпадение оценок на заданиях, проверенных двумя и более экзаменаторами: доля полностью совпавших
    оценок вопросов и средняя разница (в баллах на вопрос)."""
    by = {}
    for m in Mark.objects.filter(exam_pass__cycle=cycle):
        by.setdefault((m.exam_pass_id, m.task), []).append(m.scores)
    same = diff = n = tasks = 0
    for scores in by.values():
        if len(scores) < 2:
            continue
        tasks += 1
        a, b = scores[0], scores[1]
        for x, y in zip(a, b):
            n += 1
            same += float(x) == float(y)
            diff += abs(float(x) - float(y))
    if not n:
        return None
    return {"tasks": tasks, "same": round(100 * same / n, 1), "diff": round(diff / n, 2)}
