"""Ординатура (IMCA). Права — по Положению п. 10.3–10.4: индивидуальный профиль видят Центр (оператор IMCA)
и заведующий кафедрой ординатора; групповые отчёты без персональных данных — руководство, эксперты, деканы, заведующие."""

from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from accounts.decorators import manager_required
from accounts.models import Role
from accounts.permissions import VIEW_ALL, can_manage, has_role, unit_in_scope, units_in_scope
from core.models import log
from org.models import OrgUnit

from core import config

from . import importer, keys, program as program_report, report
from .forms import CycleForm, KeyUploadForm, PlanForm, ResidentForm, UploadForm
from .labels import ALL, CAPPED, COMPONENTS, CRIT, DIRS, LEVELS, SECTIONS, STAGES, TICKET_PARTS
from .models import Cycle, Resident, Result, TicketKey

HEAD = (Role.HEAD,)
INDICATOR_GROUPS = [(_l("Блок I — направления"), DIRS), (_l("Этапы клинического процесса (оба блока)"), STAGES),
                    (_l("Критерии клинического мышления (оба блока)"), CRIT)]
GROUP = (Role.HEAD, Role.DEAN)


def _people(user):
    """Ординаторы, чьи индивидуальные результаты пользователь вправе видеть."""
    if can_manage(user):
        return Resident.objects.all()
    return Resident.objects.filter(org_unit__in=units_in_scope(user, HEAD))


def _group_scope(user):
    """Ординаторы, входящие в групповые отчёты пользователя (None — нет доступа)."""
    if has_role(user, *VIEW_ALL):
        return Resident.objects.all()
    if has_role(user, *GROUP):
        return Resident.objects.filter(org_unit__in=units_in_scope(user, GROUP))
    return None


def _xlsx(rows, name, sheets=()):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = _("Данные")
    for row in rows:
        ws.append(row)
    for title, extra in sheets:
        w = wb.create_sheet(title)
        for row in extra:
            w.append(row)
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


@login_required
def index(request):
    if _group_scope(request.user) is None:
        raise PermissionDenied
    return render(request, "residency/index.html", {
        "cycles": Cycle.objects.all(), "people": _people(request.user).filter(is_active=True).count(),
        "can_manage": can_manage(request.user), "can_list": _people(request.user).exists() or can_manage(request.user)})


@login_required
def residents(request):
    qs = _people(request.user).select_related("org_unit")
    if not can_manage(request.user) and not qs.exists():
        raise PermissionDenied
    return render(request, "residency/residents.html", {"residents": qs, "can_manage": can_manage(request.user)})


@manager_required
def resident_form(request, pk=None):
    obj = get_object_or_404(Resident, pk=pk) if pk else None
    form = ResidentForm(request.POST or None, instance=obj)
    if form.is_valid():
        r = form.save()
        log(request.user, "update" if pk else "create", r, f"Ординатор «{r.code}» ({r.org_unit}, {r.specialty})")
        return redirect("residency:residents")
    return render(request, "form.html", {"form": form, "title": _("Ординатор"), "back": "/residency/residents/",
                                         "hint": _("Удалять ординатора с результатами нельзя: снимите отметку «обучается».")})


def _upload_page(request, title, hint, template_url, handle):
    form = UploadForm(request.POST or None, request.FILES or None)
    if form.is_valid():
        from openpyxl import load_workbook

        try:
            wb = load_workbook(form.cleaned_data["file"], read_only=True, data_only=True)
            done = handle(wb.worksheets[0])
        except ValueError as e:
            form.add_error("file", str(e))
        except Exception:  # повреждённый или не тот файл
            form.add_error("file", _("Не удалось прочитать файл. Сохраните его в Excel как .xlsx и попробуйте снова."))
        else:
            if isinstance(done, list):  # ошибки в строках — файл не принят целиком
                for e in done[:30]:
                    form.add_error("file", e)
                if len(done) > 30:
                    form.add_error("file", _("…и ещё ошибок: %(n)s.") % {"n": len(done) - 30})
            else:
                return done
    href = template_url if template_url.startswith("/") else reverse(template_url)
    return render(request, "form.html", {"form": form, "title": title, "hint": hint, "template_url": href})


@manager_required
def residents_import(request):
    deps = {}
    for u in OrgUnit.objects.filter(kind=OrgUnit.Kind.DEPARTMENT, is_active=True):
        deps[u.name.lower()] = u
        if u.short_name:
            deps[u.short_name.lower()] = u
    dirs = {c: c for c in Resident.Direction.values}
    dirs.update({str(lbl).lower(): c for c, lbl in Resident.Direction.choices})

    def handle(ws):
        rows, errors = importer.parse_residents(ws, deps, dirs)
        if errors:
            return errors
        with transaction.atomic():
            for f in rows:
                r, created = Resident.objects.update_or_create(code=f.pop("code"), defaults=f)
                log(request.user, "create" if created else "update", r, f"Ординатор «{r.code}» — из файла")
        return redirect("residency:residents")

    return _upload_page(request, _("Загрузить список ординаторов"),
                        _("Столбцы: code (логин на платформе тестирования), full_name, department (название кафедры, как в «Структуре»), "
                          "specialty, year (1 или 2), direction (therapy, obgyn, surgery, pediatrics или название), curator. "
                          "Ординатор с тем же кодом обновляется."), "residency:residents_template", handle)


@manager_required
def residents_template(request):
    return _xlsx([importer.RESIDENT_COLUMNS,
                  ["R-0001", _("Ординатор Пример"), _("Кафедра внутренних болезней №1"), _("Кардиология"), 1, "therapy", ""]],
                 "residents-template.xlsx")


@manager_required
def cycle_form(request, pk=None):
    obj = get_object_or_404(Cycle, pk=pk) if pk else None
    form = CycleForm(request.POST or None, instance=obj)
    if form.is_valid():
        c = form.save(commit=False)
        if not pk:
            c.created_by = request.user
        c.save()
        log(request.user, "update" if pk else "create", c, f"Цикл IMCA «{c}»")
        return redirect("residency:cycle", c.pk)
    return render(request, "form.html", {"form": form, "title": _("Цикл IMCA"),
                                         "hint": _("Стандарты S1–S3 вносятся после работы панели Ангоффа (Положение разд. 9). "
                                                   "Пока они пусты, уровни считаются по предварительным ориентирам из «Настроек».")})


@manager_required
def results_upload(request, pk):
    cycle = get_object_or_404(Cycle, pk=pk)
    known = dict(Resident.objects.values_list("code", "pk"))
    directions = dict(Resident.objects.values_list("code", "direction"))
    ticket = cycle.kind == Cycle.Kind.TICKET

    def handle(ws):
        if ticket:
            rows, errors = importer.parse_answers(ws, directions, {(k.direction, k.number): k for k in cycle.keys.all()})
        else:
            rows, errors = importer.parse_results(ws, directions, SECTIONS)
        if errors:
            return errors
        with transaction.atomic():
            for code, data in rows:
                Result.objects.update_or_create(cycle=cycle, resident_id=known[code], defaults={"data": data})
            log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: загружены результаты ({len(rows)})")
        return redirect("residency:cycle", cycle.pk)

    if ticket:
        if not cycle.keys.exists():
            return redirect("residency:keys_upload", cycle.pk)
        return _upload_page(request, _("Загрузить ответы по билетам: %(c)s") % {"c": cycle},
                            _("Строка 1 — коды столбцов: code, ticket (номер билета), 1…30 (буква ответа SBA, пусто — нет ответа), "
                              "cca, kfq, int, urg (баллы открытых разделов по рубрикам), critical (число критических ошибок), topics. "
                              "Дальше — по строке на ординатора. Повторная загрузка заменяет результаты."),
                            reverse("residency:answers_template", args=[cycle.pk]), handle)
    return _upload_page(request, _("Загрузить результаты: %(c)s") % {"c": cycle},
                        _("Выгрузка с платформы тестирования: строка 1 — коды столбцов, строка 2 — «Максимум» (максимальные баллы "
                          "с учётом исключённых заданий), дальше — по строке на ординатора. Повторная загрузка заменяет результаты."),
                        "residency:results_template", handle)


@manager_required
def keys_upload(request, pk):
    """Файл ключей билетов (.docx): буквы ответов SBA, коды разделов, максимумы и эталоны открытых заданий
    (их видят только экзаменаторы при проверке в системе)."""
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    form = KeyUploadForm(request.POST or None, request.FILES or None)
    if form.is_valid():
        f = form.cleaned_data["file"]
        try:
            parsed = keys.parse(f)
        except keys.KeyFileError as e:
            form.add_error("file", str(e))
        else:
            with transaction.atomic():
                for number, items in sorted(parsed["tickets"].items()):
                    TicketKey.objects.update_or_create(
                        cycle=cycle, direction=parsed["direction"], number=number,
                        defaults={"items": items, "maxima": parsed["maxima"], "codes": parsed["codes"], "source": f.name[:255],
                                  "refs": parsed["refs"].get(number, {})})
                log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: ключи билетов ({parsed['direction']}, "
                    f"№ {', '.join(str(n) for n in sorted(parsed['tickets']))}) из файла {f.name}")
            return redirect("residency:cycle", cycle.pk)
    return render(request, "form.html", {"form": form, "title": _("Загрузить ключи билетов: %(c)s") % {"c": cycle},
                                         "back": reverse("residency:cycle", args=[cycle.pk]),
                                         "hint": _("Файл «Ключи, эталонные ответы и критерии оценивания» по одному направлению. "
                                                   "Программа берёт из него буквы ответов SBA, коды разделов, максимумы и эталоны открытых заданий "
                                                   "(эталоны видят только экзаменаторы при проверке). Повторная загрузка заменяет ключи тех же билетов.")})


@manager_required
def bank_load(request, pk):
    """Все билеты направления из банка Центра одной кнопкой: ключи, тексты и эталоны (экзамен по частям — цикл на поток)."""
    from . import bank

    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    d = request.POST.get("direction")
    if request.method != "POST" or d not in bank.DIRECTIONS:
        return redirect("residency:cycle", cycle.pk)
    if cycle.passes.filter(resident__direction=d, started_at__isnull=False).exists() or \
            cycle.results.filter(resident__direction=d).exists():
        messages.error(request, _("Ординаторы этого направления уже начали экзамен — билеты заменить нельзя: изменилась бы "
                                  "проверка их ответов. Для нового потока создайте новый цикл."))
        return redirect("residency:cycle", cycle.pk)
    with transaction.atomic():
        nums = bank.load(cycle, d)
        log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: билеты из банка Центра ({d}, № {', '.join(map(str, nums))})")
    messages.success(request, _("Билеты из банка Центра загружены: %(n)s.") % {"n": len(nums)})
    return redirect("residency:online", cycle.pk)


@manager_required
def answers_template(request, pk):
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    n = max([len(k.items) for k in cycle.keys.all()] or [30])
    head = ["code", "ticket"] + [str(i) for i in range(1, n + 1)] + importer.TICKET_OPEN + ["critical", "topics"]
    example = ["R-0001", 1] + list("ABCD" * n)[:n] + [8, 12, 14, 12, 0, ""]
    meaning = [[_("Столбец"), _("Что в нём")], ["code", _("код ординатора (как в списке ординаторов)")],
               ["ticket", _("номер билета")], ["1…%s" % n, _("буква ответа на задание SBA; пусто — нет ответа")]]
    meaning += [[c, _("%(l)s — набранный балл по рубрикам") % {"l": TICKET_PARTS[c]}] for c in importer.TICKET_OPEN]
    meaning += [["critical", _("число критических ошибок (после экспертной проверки)")],
                ["topics", _("темы критических ошибок (без текста заданий)")]]
    for k in cycle.keys.all():
        meaning.append([str(k), ", ".join(f"{p}: {v:g}" for p, v in k.maxima.items())])
    return _xlsx([head, example], "imca-ticket-answers.xlsx", sheets=[(_("Пояснения"), meaning)])


@manager_required
def items(request, pk):
    """Анализ заданий SBA по каждому билету: трудность, различающая способность, неверные варианты, надёжность.
    Только Центр: на странице видны ключи."""
    cycle = get_object_or_404(Cycle, pk=pk, kind=Cycle.Kind.TICKET)
    s = config.get_many("exam_")
    results = list(Result.objects.filter(cycle=cycle).select_related("resident"))
    tables = report.ticket_tables(cycle, results, s)
    return render(request, "residency/items.html", {"c": cycle, "tables": tables, "s": s,
                                                    "alpha_min": s["exam_alpha_final"]})


@manager_required
def results_template(request):
    head = importer.RESULT_COLUMNS
    maxima = {"b1_sba": 50, "b1_tasks": 20, "b1_kfq": 20, "b1_case": 6, "b2_sba": 40, "b2_tasks": 20, "b2_kfq": 20, "b2_case": 6}
    second = [_("Максимум")] + [maxima.get(c, "") for c in head[1:]]
    example = ["R-0001", "ru", 38, 13, 12.5, 4, 78, 1, 30, 14, 13, 4, 74, 0] + [72, 70, 61, 75, 68, 66, 74, 80] + \
        [70, 64, 69, 71, 66] + [74, 69, 60, 67, 70, 68, 71] + [_("неотложные состояния")] + \
        [71, 66, 73, 70, 68, 75, 62, 69, 64]
    meaning = [[_("Столбец"), _("Что в нём")], ["code", _("логин ординатора на платформе тестирования")],
               ["lang", _("язык экзамена: ru или tg")]]
    for b in (1, 2):
        for c, lbl in COMPONENTS.items():
            meaning.append([f"b{b}_{c}", _("Блок %(b)s: %(l)s — набранный балл") % {"b": b, "l": lbl}])
        meaning.append([f"b{b}_safety", _("Блок %(b)s: субтест безопасности, %%") % {"b": b}])
        meaning.append([f"b{b}_critical", _("Блок %(b)s: число критических ошибок") % {"b": b}])
    meaning += [[k, str(v) + ", %"] for k, v in ALL.items()]
    meaning.append(["topics", _("темы критических ошибок (без текста заданий)")])
    for direction, label in Resident.Direction.choices:
        for k, title in SECTIONS[direction].items():
            meaning.append([k, _("Блок II, %(d)s: %(t)s, %%") % {"d": label, "t": title}])
    return _xlsx([head, second, example], "imca-results-template.xlsx", sheets=[(_("Пояснения"), meaning)])


@login_required
def cycle(request, pk):
    c = get_object_or_404(Cycle, pk=pk)
    scope = _group_scope(request.user)
    if scope is None:
        raise PermissionDenied
    s = report.settings()
    if c.kind == Cycle.Kind.TICKET:
        from .online import expire

        expire(c)  # попытки с истёкшим временем — в результаты
    results = Result.objects.filter(cycle=c, resident__in=scope).select_related("resident__org_unit")
    rows, (std1, set1, std2, set2) = report.evaluate(c, results, s)
    min_n = int(s["imca_min_group"])
    names = report.section_names(c)
    by_unit, hidden_u = report.groups(rows, lambda r: r.resident.org_unit.name, min_n, _("Прочие кафедры (малые группы)"), names)
    by_dir, hidden_d = report.groups(rows, lambda r: r.resident.get_direction_display(), min_n, _("Прочие направления"), names)
    personal = set(_people(request.user).values_list("pk", flat=True))
    weights = sum(int(s[f"imca_w_{k}"]) for k in COMPONENTS)
    return render(request, "residency/cycle.html", {
        "c": c, "rows": [(r, ev) for r, ev in rows if r.resident_id in personal], "n": len(rows),
        "total": report.overall(rows, names) if len(rows) >= min_n else None, "min_n": min_n,
        "ticket": c.kind == Cycle.Kind.TICKET, "keys": c.keys.all() if can_manage(request.user) else [],
        "by_unit": by_unit, "by_dir": by_dir, "hidden": max(hidden_u, hidden_d),
        "std1": std1, "std2": std2, "set1": set1, "set2": set2, "weights_ok": weights == 100, "weights": weights,
        "indicator_groups": INDICATOR_GROUPS, "levels": LEVELS, "parts": TICKET_PARTS, "can_manage": can_manage(request.user),
        "examiner": has_role(request.user, Role.EXPERT, Role.EXTERNAL), "directions": Resident.Direction.choices})


@login_required
def program(request):
    """Отчёт по программе ординатуры: независимая оценка качества подготовки — только группы."""
    scope = _group_scope(request.user)
    if scope is None:
        raise PermissionDenied
    s = report.settings()
    data = program_report.build(scope, s, _("Прочие кафедры (малые группы)"), _("%(n)s-й год обучения"))
    if request.GET.get("format") == "xlsx":
        return _xlsx(_program_rows(data), "imca-program.xlsx")
    exam = config.get_many("exam_")
    data["reliability"] = program_report.reliability(exam)
    return render(request, "residency/program.html", {**data, "parts": TICKET_PARTS, "safety_min": s["imca_safety_min"],
                                                      "alpha_min": exam["exam_alpha_final"],
                                                      "few": exam["exam_min_students"]})


def _program_rows(data):
    rows = [[_("Отчёт по программе ординатуры: независимая оценка IMCA")]]
    for d in data["directions"]:
        if not d["columns"]:
            continue
        rows += [[], [str(d["title"])], [_("Раздел программы")] + [str(col["cycle"]) for col in d["columns"]] + [_("Изменение")]]
        rows.append([_("Ординаторов")] + [col["n"] for col in d["columns"]])
        for r in d["sections"] + d["parts"]:
            rows.append([r["title"]] + r["values"] + [r["delta"]])
        rows.append([_("Ниже уровня 3, % ординаторов")] + [col["below3"] for col in d["columns"]])
        rows.append([_("С критическими ошибками, % ординаторов")] + [col["critical_share"] for col in d["columns"]])
    return rows


def _result_for(request, pk):
    r = get_object_or_404(Result.objects.select_related("resident__org_unit", "cycle"), pk=pk)
    if not (can_manage(request.user) or unit_in_scope(request.user, r.resident.org_unit, HEAD)):
        raise PermissionDenied
    return r


@login_required
def profile(request, pk):
    r = _result_for(request, pk)
    s = report.settings()
    [(_r, ev)], (std1, set1, std2, set2) = report.evaluate(r.cycle, [r], s)
    peers = Result.objects.filter(cycle=r.cycle, resident__direction=r.resident.direction,
                                  resident__year=r.resident.year).select_related("resident")
    finals = [e["final"]["scaled"] for _x, e in report.evaluate(r.cycle, peers, s)[0] if e["final"]]
    percentile = None
    if ev["final"] and len(finals) >= int(s["imca_min_group"]):
        percentile = round(100 * sum(1 for f in finals if f < ev["final"]["scaled"]) / len(finals))
    history = Result.objects.filter(resident=r.resident).exclude(pk=r.pk).select_related("cycle")
    if r.cycle.kind == Cycle.Kind.TICKET:
        own = report.section_names(r.cycle).get(r.resident.direction, {})
        return render(request, "residency/profile_ticket.html", {
            "r": r, "ev": ev, "std": std2, "set": set2, "levels": LEVELS, "capped": CAPPED, "parts": TICKET_PARTS,
            "sections": own, "names": {**TICKET_PARTS, **own}, "percentile": percentile,
            "safety_min": s["imca_safety_min"], "max_critical": int(s["imca_max_critical"]), "history": history})
    own = SECTIONS[r.resident.direction]
    mid = (std1[1] + std2[1]) / 2
    rows = [(INDICATOR_GROUPS[0][0], DIRS, r.data.get("dirs") or {}, std1[1]),
            (_("Блок II — разделы: %(d)s") % {"d": r.resident.get_direction_display()}, own, r.data.get("sections") or {}, std2[1]),
            (INDICATOR_GROUPS[1][0], STAGES, r.data.get("stages") or {}, mid),
            (INDICATOR_GROUPS[2][0], CRIT, r.data.get("crit") or {}, mid)]
    return render(request, "residency/profile.html", {
        "r": r, "ev": ev, "std1": std1, "std2": std2, "set1": set1, "set2": set2, "levels": LEVELS, "capped": CAPPED,
        "components": COMPONENTS, "names": {**ALL, **own}, "percentile": percentile,
        "safety_min": s["imca_safety_min"], "history": history, "blocks": [("b1", _("Блок I")), ("b2", _("Блок II"))],
        # Стандарт уровня 3: S2 Блока I — для направлений, S2 Блока II — для его разделов,
        # среднее S2 блоков — для этапов и критериев (как в imca.evaluate).
        "indicator_rows": rows})


@login_required
def plan(request, pk):
    r = _result_for(request, pk)
    form = PlanForm(request.POST or None, instance=r)
    if form.is_valid():
        form.save()
        log(request.user, "update", r, f"План развития ординатора «{r.resident.code}», цикл «{r.cycle}»")
        return redirect("residency:profile", r.pk)
    return render(request, "form.html", {"form": form, "title": _("Рекомендации и план развития"),
                                         "back": f"/residency/results/{r.pk}/"})
