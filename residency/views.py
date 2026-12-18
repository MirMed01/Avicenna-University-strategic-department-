"""Ординатура (IMCA). Права — по Положению п. 10.3–10.4: индивидуальный профиль видят Центр (оператор IMCA)
и заведующий кафедрой ординатора; групповые отчёты без персональных данных — руководство, эксперты, деканы, заведующие."""

from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from accounts.decorators import manager_required
from accounts.models import Role
from accounts.permissions import VIEW_ALL, can_manage, has_role, unit_in_scope, units_in_scope
from core.models import log
from org.models import OrgUnit

from . import importer, report
from .forms import CycleForm, PlanForm, ResidentForm, UploadForm
from .labels import ALL, CAPPED, COMPONENTS, CRIT, DIRS, LEVELS, SECTIONS, STAGES
from .models import Cycle, Resident, Result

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
    return render(request, "form.html", {"form": form, "title": title, "hint": hint, "template_url": template_url})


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

    def handle(ws):
        rows, errors = importer.parse_results(ws, directions, SECTIONS)
        if errors:
            return errors
        with transaction.atomic():
            for code, data in rows:
                Result.objects.update_or_create(cycle=cycle, resident_id=known[code], defaults={"data": data})
            log(request.user, "update", cycle, f"Цикл IMCA «{cycle}»: загружены результаты ({len(rows)})")
        return redirect("residency:cycle", cycle.pk)

    return _upload_page(request, _("Загрузить результаты: %(c)s") % {"c": cycle},
                        _("Выгрузка с платформы тестирования: строка 1 — коды столбцов, строка 2 — «Максимум» (максимальные баллы "
                          "с учётом исключённых заданий), дальше — по строке на ординатора. Повторная загрузка заменяет результаты."),
                        "residency:results_template", handle)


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
    results = Result.objects.filter(cycle=c, resident__in=scope).select_related("resident__org_unit")
    rows, (std1, set1, std2, set2) = report.evaluate(c, results, s)
    min_n = int(s["imca_min_group"])
    by_unit, hidden_u = report.groups(rows, lambda r: r.resident.org_unit.name, min_n, _("Прочие кафедры (малые группы)"))
    by_dir, hidden_d = report.groups(rows, lambda r: r.resident.get_direction_display(), min_n, _("Прочие направления"))
    personal = set(_people(request.user).values_list("pk", flat=True))
    weights = sum(int(s[f"imca_w_{k}"]) for k in COMPONENTS)
    return render(request, "residency/cycle.html", {
        "c": c, "rows": [(r, ev) for r, ev in rows if r.resident_id in personal], "n": len(rows),
        "total": report.overall(rows) if len(rows) >= min_n else None, "min_n": min_n,
        "by_unit": by_unit, "by_dir": by_dir, "hidden": max(hidden_u, hidden_d),
        "std1": std1, "std2": std2, "set1": set1, "set2": set2, "weights_ok": weights == 100, "weights": weights,
        "indicator_groups": INDICATOR_GROUPS, "levels": LEVELS, "can_manage": can_manage(request.user)})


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
    peers = Result.objects.filter(cycle=r.cycle, resident__direction=r.resident.direction, resident__year=r.resident.year)
    finals = [e["final"]["scaled"] for _x, e in report.evaluate(r.cycle, peers, s)[0] if e["final"]]
    percentile = None
    if ev["final"] and len(finals) >= int(s["imca_min_group"]):
        percentile = round(100 * sum(1 for f in finals if f < ev["final"]["scaled"]) / len(finals))
    history = Result.objects.filter(resident=r.resident).exclude(pk=r.pk).select_related("cycle")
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
