"""Экзамен в системе: страницы ординатора (по личному коду, без входа) и страницы Центра (выдача кодов, ход
экзамена, тексты билетов, слепая проверка открытых заданий)."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

from accounts.decorators import manager_required
from accounts.models import Role
from accounts.permissions import can_manage, has_role
from core.models import log

from . import keys, online
from .forms import KeyUploadForm
from .labels import TICKET_PARTS
from .models import Cycle, Pass, Resident, TicketKey

COOKIE = "kanon_exam"
EXAMINERS = (Role.EXPERT, Role.EXTERNAL)


# ---------- ординатор ----------

def _pass(code):
    code = "".join(ch for ch in code.upper() if ch.isalnum())
    p = Pass.objects.select_related("cycle", "resident").filter(code=code).first()
    if p is None:
        raise Http404
    return p


def _message(request, title, text, status=200):
    return render(request, "residency/exam_message.html", {"title": title, "text": text}, status=status)


def _device_ok(request, p):
    token = request.COOKIES.get(f"{COOKIE}_{p.pk}", "")
    return bool(token) and online.device_hash(token) == p.device


def _blocked(request, p):
    """None — можно продолжать; иначе страница с объяснением."""
    st = online.state(p)
    if st == "done":
        online.finish(p)
        return _message(request, _("Ответы приняты"), _("Экзамен завершён, ответы сохранены. Результаты сообщит Центр."))
    if st == "not_open":
        when = timezone.localtime(p.cycle.opens_at).strftime("%d.%m.%Y %H:%M") if p.cycle.opens_at else "—"
        return _message(request, _("Экзамен ещё не начался"), _("Билет откроется %(t)s. Обновите страницу в это время.") % {"t": when})
    if st == "closed":
        return _message(request, _("Экзамен закрыт"), _("Время экзамена истекло. Обратитесь к наблюдателю."))
    if st == "running" and not _device_ok(request, p):
        return _message(request, _("Код уже используется"),
                        _("Билет открыт на другом устройстве. Если телефон разрядился или сломался, обратитесь к наблюдателю: "
                          "Центр разрешит продолжить на этом устройстве с сохранёнными ответами."), status=403)
    return None


def _with_cookie(resp, p, token):
    resp.set_cookie(f"{COOKIE}_{p.pk}", token, max_age=12 * 3600, httponly=True, samesite="Lax", secure=not settings.DEBUG)
    return resp


def exam_entry(request):
    code = "".join(ch for ch in request.GET.get("code", "") if ch.isalnum())
    if code:
        return redirect("exam:start", code=code.upper())
    return render(request, "residency/exam_entry.html")


ROOM = "kanon_exam_room"
ROOM_TRIES = 10


def _room_open(c, now=None):
    now = now or timezone.now()
    return bool(c.entry_code and c.opens_at and c.opens_at <= now and (not c.closes_at or now < c.closes_at))


def _room_people(c):
    """Кого можно выбрать в этом потоке: обучающиеся ординаторы направлений с готовыми билетами, ещё не завершившие."""
    dirs = {k.direction for k in online.ready_keys(c)}
    qs = Resident.objects.filter(direction__in=dirs, is_active=True).exclude(
        passes__cycle=c, passes__finished_at__isnull=False)
    if "(демо)" not in c.title:
        qs = qs.exclude(code__startswith=online.DEMO_PREFIX)
    return qs


def exam_room(request):
    """Вход по списку: код аудитории (его пишет наблюдатель) → кафедра → год → ФИО → билет. Без карточек.
    Подменить другого нельзя незаметно: после «Начать» билет привязан к телефону, а второй вход видит наблюдатель."""
    from org.models import OrgUnit

    if request.method == "POST" and "room" in request.POST:
        tries = request.session.get("kanon_exam_room_tries", 0)
        if tries >= ROOM_TRIES:
            return _message(request, _("Слишком много попыток"), _("Обратитесь к наблюдателю."), status=403)
        code = "".join(ch for ch in request.POST["room"].upper() if ch.isalnum())
        c = Cycle.objects.filter(kind=Cycle.Kind.TICKET, entry_code=code).first() if code else None
        if c and _room_open(c):
            request.session[ROOM] = c.pk
            return redirect("exam:room")
        request.session["kanon_exam_room_tries"] = tries + 1
        return render(request, "residency/exam_room.html", {"error": True})
    pk = request.session.get(ROOM)
    c = Cycle.objects.filter(pk=pk, kind=Cycle.Kind.TICKET).first() if pk else None
    if c is not None and not _room_open(c):
        c = None
    if request.method == "POST" and "resident" in request.POST:
        r = _room_people(c).filter(pk=request.POST["resident"]).first() if c and request.POST["resident"].isdigit() else None
        p = online.issue_one(c, r) if r else None
        if p is None:
            return _message(request, _("Нельзя открыть билет"), _("Обратитесь к наблюдателю."), status=403)
        return redirect("exam:start", code=p.code)
    if c is None:
        return render(request, "residency/exam_room.html")
    people = _room_people(c)
    depts = OrgUnit.objects.filter(pk__in=people.values("org_unit")).order_by("name")
    dept = request.GET.get("dept", "")
    year = request.GET.get("year", "")
    names = []
    if dept.isdigit():
        names = people.filter(org_unit_id=int(dept)).order_by("full_name")
        if year in ("1", "2"):
            names = names.filter(year=int(year))
    return render(request, "residency/exam_room.html", {"c": c, "depts": depts, "dept": dept, "year": year,
                                                         "names": names, "chosen": dept.isdigit()})


def exam_start(request, code):
    p = _pass(code)
    key = online.key_of(p)
    if key is None or not key.questions:
        return _message(request, _("Билет не готов"), _("Тексты этого билета ещё не загружены. Обратитесь к наблюдателю."))
    st = online.state(p)
    if st == "running" and _device_ok(request, p):
        return redirect("exam:item", code=p.code, n=1)
    if st == "running" and not p.device:  # Центр разрешил другое устройство: привязать это, ответы сохраняются
        token = online.rebind(p)
        return _with_cookie(redirect("exam:item", code=p.code, n=1), p, token)
    blocked = _blocked(request, p)
    if blocked is not None:
        return blocked
    if request.method == "POST" and request.POST.get("confirm") == "1":
        with transaction.atomic():
            p = Pass.objects.select_for_update().select_related("cycle", "resident").get(pk=p.pk)
            if p.started_at:  # двойное нажатие или второе устройство
                return redirect("exam:start", code=p.code)
            token = online.start(p, key)
        return _with_cookie(redirect("exam:item", code=p.code, n=1), p, token)
    return render(request, "residency/exam_start.html", {
        "p": p, "n_sba": len(key.questions), "n_open": len(key.tasks), "duration": p.cycle.duration,
        "closes": p.cycle.closes_at})


def exam_item(request, code, n):
    p = _pass(code)
    blocked = _blocked(request, p)
    if blocked is not None:
        return blocked
    key = online.key_of(p)
    order = online.items(p, key)
    if not 1 <= n <= len(order):
        raise Http404
    kind, i = order[n - 1]
    if request.method == "POST":
        if kind == "sba":
            online.save_sba(p, i, request.POST.get("a", ""))
        else:
            task = key.tasks[i]
            online.save_open(p, task, [request.POST.get(f"q{j}", "") for j in range(len(task["questions"]))])
        p.last_seen_at = timezone.now()
        p.save(update_fields=["answers", "last_seen_at"])
        if request.headers.get("X-Autosave") == "1":
            return HttpResponse(status=204)
        go = request.POST.get("go", "")
        if go == "finish":
            return redirect("exam:finish", code=p.code)
        if go.isdigit() and 1 <= int(go) <= len(order):
            return redirect("exam:item", code=p.code, n=int(go))
        return redirect("exam:item", code=p.code, n=min(n + 1, len(order)))
    done = online.answered(p, key)
    ctx = {"p": p, "n": n, "total": len(order), "nav": list(zip(range(1, len(order) + 1), done)),
           "deadline": int(online.deadline(p).timestamp()) if online.deadline(p) else None,
           "n_sba": len(p.order.get("q", []))}
    if kind == "sba":
        q = key.questions[i]
        chosen = (p.answers.get("sba") or {}).get(str(i))
        letters = p.order["o"][i]
        ctx["q"] = q
        ctx["options"] = [("ABCDE"[pos], q["options"][orig], orig == chosen) for pos, orig in enumerate(letters)]
    else:
        task = key.tasks[i]
        given = (p.answers.get("open") or {}).get(str(task["n"]), [])
        ctx["task"] = task
        ctx["part"] = TICKET_PARTS[task["part"]]
        ctx["questions"] = [(j, qtext, given[j] if j < len(given) else "") for j, qtext in enumerate(task["questions"])]
    return render(request, "residency/exam_item.html", ctx)


def exam_finish(request, code):
    p = _pass(code)
    blocked = _blocked(request, p)
    if blocked is not None:
        return blocked
    key = online.key_of(p)
    done = online.answered(p, key)
    if request.method == "POST" and request.POST.get("confirm") == "1":
        online.finish(p)
        return _message(request, _("Ответы приняты"), _("Экзамен завершён, ответы сохранены. Результаты сообщит Центр."))
    missing = [n for n, ok in enumerate(done, start=1) if not ok]
    return render(request, "residency/exam_finish.html", {"p": p, "missing": missing, "total": len(done)})


# ---------- Центр ----------

@manager_required
def texts_upload(request, pk):
    """Файл экзаменационных билетов (.docx): тексты заданий для экзамена в системе. Принимается только целиком
    и только если сходится с загруженным ключом (число заданий, текст верного варианта, эталоны открытых заданий)."""
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    form = KeyUploadForm(request.POST or None, request.FILES or None)
    form.fields["file"].label = _("Файл билетов (.docx)")
    if form.is_valid():
        f = form.cleaned_data["file"]
        try:
            parsed = keys.parse_tickets(f)
        except keys.KeyFileError as e:
            form.add_error("file", str(e))
        else:
            problems, found = [], {}
            for number, questions in sorted(parsed["tickets"].items()):
                k = TicketKey.objects.filter(cycle=cycle, direction=parsed["direction"], number=number).first()
                if k is None:
                    problems.append(_("Билет № %(t)s: сначала загрузите ключ этого билета.") % {"t": number})
                    continue
                found[number] = k
                problems += [_("Билет № %(t)s: %(p)s") % {"t": number, "p": x} for x in keys.check(questions, k.items)]
                tasks = parsed["tasks"].get(number, [])
                if tasks:
                    problems += [_("Билет № %(t)s: %(p)s") % {"t": number, "p": x}
                                 for x in keys.check_tasks(tasks, {int(n): r for n, r in k.refs.items()}, k.maxima)]
            for e in problems[:30]:
                form.add_error("file", e)
            if not problems:
                with transaction.atomic():
                    for number, k in found.items():
                        k.questions = parsed["tickets"][number]
                        k.tasks = parsed["tasks"].get(number, [])
                        k.save(update_fields=["questions", "tasks", "created_at"])
                    log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: тексты билетов ({parsed['direction']}, "
                        f"№ {', '.join(str(n) for n in sorted(found))}) из файла {f.name}")
                return redirect("residency:online", cycle.pk)
    return render(request, "form.html", {
        "form": form, "title": _("Загрузить тексты билетов: %(c)s") % {"c": cycle},
        "back": reverse("residency:online", args=[cycle.pk]),
        "hint": _("Файл «Экзаменационные билеты» (экземпляр ординатора) по одному направлению. Сначала загрузите ключи. "
                  "Программа сверит каждый билет с ключом: число заданий, текст верного варианта, эталон на каждый вопрос "
                  "открытых заданий и сумму баллов. При любом расхождении файл не принимается.")})


@manager_required
def online_page(request, pk):
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    online.expire(cycle)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "issue":
            year = request.POST.get("year")
            n = online.issue(cycle, int(year) if year in ("1", "2") else None)
            log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: выданы коды экзамена ({n}{', год ' + year if year in ('1', '2') else ''})")
        elif action in ("reset", "finish"):
            p = get_object_or_404(Pass, pk=request.POST.get("pass"), cycle=cycle)
            if action == "reset":
                p.device = ""
                p.save(update_fields=["device"])
                log(request.user, "update", cycle, f"Экзамен «{cycle}»: ординатору {p.resident.code} разрешено другое устройство")
            elif p.started_at:
                online.finish(p)
                log(request.user, "update", cycle, f"Экзамен «{cycle}»: попытка ординатора {p.resident.code} завершена Центром")
        return redirect("residency:online", cycle.pk)
    now = timezone.now()
    keys_ = list(cycle.keys.all())
    passes = list(cycle.passes.select_related("resident__org_unit"))
    key_by = {(k.direction, k.number): k for k in keys_}
    rows = []
    for p in passes:
        k = key_by.get((p.resident.direction, p.ticket))
        done = online.answered(p, k) if (k and p.started_at) else []
        end = online.deadline(p)
        left = int((end - now).total_seconds() // 60) if (end and p.started_at and not p.finished_at and end > now) else None
        rows.append({"p": p, "state": online.state(p, now), "answered": sum(done), "total": len(done), "left": left,
                     "device": bool(p.device)})
    return render(request, "residency/online.html", {
        "c": cycle, "keys": keys_, "rows": rows, "ready": online.ready_keys(cycle),
        "counts": {s: sum(1 for r in rows if r["state"] == s) for s in ("not_open", "ready", "running", "done", "closed")}})


@manager_required
def gforms(request, pk):
    """Запасной вариант — Google Формы: сценарий Apps Script создаёт тест на каждый билет цикла с текстами."""
    from . import gforms as gf

    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    keys_ = online.ready_keys(cycle)
    dirs = {k.direction for k in keys_}
    departments = sorted(set(Resident.objects.filter(direction__in=dirs, is_active=True)
                             .exclude(code__startswith=online.DEMO_PREFIX).values_list("org_unit__name", flat=True)))
    log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: выгружен сценарий Google Форм ({len(keys_)} билетов)")
    resp = HttpResponse(gf.script(cycle, keys_, departments), content_type="text/plain; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="imca-google-forms-{cycle.pk}.gs"'
    return resp


@manager_required
def cards(request, pk):
    import segno

    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    base = getattr(settings, "KANON_PUBLIC_URL", "") or request.build_absolute_uri("/")[:-1]
    slips = []
    for p in cycle.passes.select_related("resident__org_unit").filter(started_at__isnull=True):
        url = f"{base}/e/{p.code}/"
        slips.append({"p": p, "url": url, "qr": mark_safe(segno.make(url, error="m").svg_inline(scale=3, dark="#000"))})
    return render(request, "residency/cards.html", {"c": cycle, "slips": slips, "entry": f"{base}/e/"})


def _examiner(user):
    return can_manage(user) or has_role(user, *EXAMINERS)


@login_required
def marking(request, pk):
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    if not _examiner(request.user):
        raise PermissionDenied
    online.expire(cycle)
    key_by = {(k.direction, k.number): k for k in cycle.keys.all()}
    works = []
    for p in cycle.passes.filter(finished_at__isnull=False).select_related("resident").prefetch_related("marks").order_by("blind"):
        k = key_by.get((p.resident.direction, p.ticket))
        if not k or not k.tasks:
            continue
        cells = []
        for t in k.tasks:
            ms = [m for m in p.marks.all() if m.task == t["n"]]
            cells.append({"n": t["n"], "count": len(ms), "mine": any(m.examiner_id == request.user.pk for m in ms),
                          "has_ref": str(t["n"]) in k.refs})
        works.append({"p": p, "direction": p.resident.get_direction_display(), "cells": cells,
                      "left": sum(1 for c in cells if not c["count"])})
    return render(request, "residency/marking.html", {
        "c": cycle, "works": works, "agreement": online.agreement(cycle) if can_manage(request.user) else None,
        "tasks": max((len(w["cells"]) for w in works), default=0)})


@login_required
def mark_task(request, pk, blind, task):
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    if not _examiner(request.user):
        raise PermissionDenied
    p = get_object_or_404(Pass.objects.select_related("resident", "cycle"), cycle=cycle, blind=blind, finished_at__isnull=False)
    k = online.key_of(p)
    t = next((x for x in (k.tasks if k else []) if x["n"] == task), None)
    ref = (k.refs.get(str(task)) if k else None) or {}
    if t is None or not ref.get("answers"):
        raise Http404
    mine = p.marks.filter(task=task, examiner=request.user).first()
    given = (p.answers.get("open") or {}).get(str(task), [])
    errors = []
    if request.method == "POST":
        scores = []
        for j, a in enumerate(ref["answers"]):
            raw = request.POST.get(f"s{j}", "")
            try:
                v = float(raw.replace(",", "."))
            except ValueError:
                v = None
            if v is None or not 0 <= v <= float(a["max"]):
                errors.append(j + 1)
            scores.append(v)
        if not errors:
            online.save_mark(p, t, request.user, scores, request.POST.get("critical") == "1")
            log(request.user, "update", cycle, f"Экзамен «{cycle}»: проверено задание {task} работы № {blind}")
            nxt = _next_unmarked(cycle, request.user)
            return redirect(nxt or reverse("residency:marking", args=[cycle.pk]))
    rows = []
    for j, (qtext, a) in enumerate(zip(t["questions"], ref["answers"])):
        current = mine.scores[j] if (mine and j < len(mine.scores)) else None
        rows.append({"j": j, "q": qtext, "answer": given[j] if j < len(given) else "", "ref": a["answer"],
                     "choices": [x for x in range(int(float(a["max"])) + 1)], "current": current})
    return render(request, "residency/mark_task.html", {
        "c": cycle, "p": p, "t": t, "ref": ref, "rows": rows, "mine": mine, "errors": errors,
        "two": all(float(a["max"]) == 2 for a in ref["answers"]),
        "part": TICKET_PARTS[t["part"]], "others": p.marks.filter(task=task).exclude(examiner=request.user).count()})


def _next_unmarked(cycle, user):
    """Следующее задание, которое ещё никто не проверил (чтобы экзаменаторы не делали одну работу дважды)."""
    key_by = {(k.direction, k.number): k for k in cycle.keys.all()}
    for p in cycle.passes.filter(finished_at__isnull=False).select_related("resident").prefetch_related("marks").order_by("blind"):
        k = key_by.get((p.resident.direction, p.ticket))
        for t in (k.tasks if k else []):
            if str(t["n"]) in k.refs and not any(m.task == t["n"] for m in p.marks.all()):
                return reverse("residency:mark_task", args=[cycle.pk, p.blind, t["n"]])
    return None
