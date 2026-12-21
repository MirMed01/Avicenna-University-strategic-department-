"""Отчёт по программе ординатуры — независимая оценка качества подготовки по результатам IMCA (Центр, не кафедра).

Смотрит не на ординатора, а на программу: какие разделы направления освоены, как меняются от цикла к циклу,
на каких кафедрах и годах обучения слабее, сколько опасных ошибок и можно ли доверять самому тесту (надёжность).
Только группы не меньше порога из «Настроек» (Положение п. 10.4): малые группы объединяются или скрываются.
Раздел ниже порога освоения из «Настроек» — вход для плана исправления; порог не задан — раздел не отмечается.
"""

from . import report
from .labels import TICKET_PARTS
from .models import Cycle, Resident, Result


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def _row(title, values, threshold, code=None):
    known = [v for v in values if v is not None]
    last = values[-1] if values else None
    prev = known[-2] if len(known) >= 2 and last is not None else None
    return {"code": code, "title": title, "values": values, "last": last,
            "delta": None if prev is None else round(last - prev, 1),
            "low": threshold is not None and last is not None and last < threshold}


def _column(cycle, rows, names):
    """Сводка одного цикла по направлению: разделы программы по названию (чтобы цикл платформы и билеты сходились)."""
    summary = report.overall(rows, names)
    finals = sum(summary["levels"])
    safety = _mean([ev["b2"].get("safety") for _, ev in rows if ev["b2"]])
    return {"cycle": cycle, "n": summary["n"], "final": summary["final"],
            "sections": {str(label): v for label, v in summary["sections"]},
            "parts": summary["parts"] if cycle.kind == Cycle.Kind.TICKET else {},
            "below3": round(100 * (summary["levels"][0] + summary["levels"][1]) / finals, 1) if finals else None,
            "critical_share": round(100 * summary["with_critical"] / summary["n"], 1), "safety": safety}


def build(scope, s, other_units, year_title):
    """Отчёт по всем циклам с результатами. scope — ординаторы, которых пользователь вправе видеть в группах."""
    min_n = int(s["imca_min_group"])
    threshold = float(s["imca_program_min"]) or None
    cycles = []
    qs = Cycle.objects.order_by("exam_date", "id")
    # Учебные циклы с вымышленными баллами — только пока настоящих результатов нет, чтобы не смешивать с настоящими.
    if Result.objects.filter(cycle__is_demo=False).exists():
        qs = qs.filter(is_demo=False)
    for c in qs:
        results = Result.objects.filter(cycle=c, resident__in=scope).select_related("resident__org_unit")
        if results.exists():
            rows, _ = report.evaluate(c, results, s)
            cycles.append((c, rows, report.section_names(c)))
    directions, low = [], []
    for code, title in Resident.Direction.choices:
        columns, small, latest = [], 0, None
        for c, rows, names in cycles:
            mine = [(r, ev) for r, ev in rows if r.resident.direction == code]
            if len(mine) >= min_n:
                columns.append(_column(c, mine, names))
                latest = (mine, names)
            elif mine:
                small += 1
        d = {"code": code, "title": title, "columns": columns, "small": small, "sections": [], "parts": [],
             "units": [], "years": [], "latest": []}
        directions.append(d)
        if not columns:
            continue
        labels = list(dict.fromkeys(label for col in columns for label in col["sections"]))
        d["sections"] = [_row(label, [col["sections"].get(label) for col in columns], threshold) for label in labels]
        if any(col["parts"] for col in columns):
            d["parts"] = [_row(str(label), [col["parts"].get(p) for col in columns], threshold, p)
                          for p, label in TICKET_PARTS.items()]
        mine, names = latest
        d["units"] = report.groups(mine, lambda r: r.resident.org_unit.name, min_n, other_units, names)[0]
        # Годы — только группы нужного размера: «прочие годы» совпали бы со всем направлением и ничего не сравнивали бы.
        d["years"] = [g for g in report.groups(mine, lambda r: year_title % {"n": r.resident.year}, min_n, "", names)[0]
                      if g["title"]]
        d["latest"] = [r for r in d["sections"] if r["values"][-1] is not None]
        for g in d["units"] + d["years"]:
            g["sections"] = {str(label): v for label, v in g["sections"]}
        low += [(str(title), r["title"], r["last"]) for r in d["sections"] if r["low"]]
    return {"directions": directions, "low": low, "threshold": threshold, "min_n": min_n}


def reliability(s_exam):
    """Надёжность теста по каждому билету каждого цикла (по всем ответам цикла: это свойство теста, не людей)."""
    out = []
    for c in Cycle.objects.filter(kind=Cycle.Kind.TICKET).order_by("exam_date", "id"):
        results = list(Result.objects.filter(cycle=c).select_related("resident"))
        for t in report.ticket_tables(c, results, s_exam):
            if t["n"]:
                out.append({"cycle": c, "key": t["key"], "n": t["n"], "alpha": t["d"]["alpha"] if t["d"] else None,
                            "review": t.get("review", 0)})
    return out
