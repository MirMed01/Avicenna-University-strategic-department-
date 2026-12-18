"""Расчёт результатов цикла и групповой отчёт (Положение п. 10.4): без персональных данных, малые группы объединяются."""

from core import config

from . import imca
from .labels import ALL, SECTIONS


def settings():
    return {k: float(v) for k, v in config.get_many("imca_").items()}


def evaluate(cycle, results, s=None):
    """[(результат, расчёт)] — расчёт по текущим настройкам и стандартам цикла."""
    s = s or settings()
    std1, set1 = cycle.standards(1, s)
    std2, set2 = cycle.standards(2, s)
    sem1 = None if cycle.sem1 is None else float(cycle.sem1)
    sem2 = None if cycle.sem2 is None else float(cycle.sem2)
    if cycle.kind == cycle.Kind.TICKET:
        keys = {(k.direction, k.number): k for k in cycle.keys.all()}
        rows = []
        for r in results:
            k = keys.get((r.resident.direction, r.data.get("ticket")))
            rows.append((r, imca.ticket(r.data, k.items, k.maxima, std2, sem2, s) if k else
                         {"b1": None, "b2": None, "final": None, "sections": {}, "deficits": []}))
        return rows, (std1, set1, std2, set2)
    return [(r, imca.evaluate(r.data, std1, std2, sem1, sem2, s)) for r in results], (std1, set1, std2, set2)


def section_names(cycle):
    """{направление: {код раздела: название}}: для билетов — из спецификации ключей, иначе — Концепция п. 11.4."""
    if cycle.kind != cycle.Kind.TICKET:
        return SECTIONS
    names = {}
    for k in cycle.keys.all():
        codes = names.setdefault(k.direction, {})
        for it in k.items:
            codes.setdefault(it["code"], k.codes.get(it["code"]) or it["code"])
    return names


def _summary(title, rows, names=None):
    n = len(rows)
    finals = [ev["final"] for _, ev in rows if ev["final"]]
    levels = [sum(1 for f in finals if f["level"] == lv) for lv in (1, 2, 3, 4)]

    def mean(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    def ind(key):
        group = "dirs" if key[0] == "d" else "stages" if key[0] == "e" else "crit"
        return mean([(r.data.get(group) or {}).get(key) for r, _ in rows])

    crit = sum(1 for r, ev in rows if any(((ev.get(b) or r.data.get(b) or {}).get("critical") or 0) > 0 for b in ("b1", "b2")))
    capped = sum(1 for _, ev in rows if any(ev[b] and ev[b]["capped"] for b in ("b1", "b2")))
    # Разделы Блока II — только если вся группа одного направления (у направлений разные разделы).
    dirs = {r.resident.direction for r, _ in rows}
    sections = []
    if len(dirs) == 1:
        for k, label in (names or SECTIONS).get(dirs.pop(), {}).items():
            sections.append((label, mean([(ev.get("sections") or r.data.get("sections") or {}).get(k) for r, ev in rows])))
    return {"title": title, "n": n, "sections": sections, "levels": levels, "final": mean([f["scaled"] for f in finals]),
            "b1": mean([ev["b1"]["scaled"] for _, ev in rows if ev["b1"]]),
            "b2": mean([ev["b2"]["scaled"] for _, ev in rows if ev["b2"]]),
            "parts": {p: mean([((ev.get("b2") or {}).get("parts") or {}).get(p) for _, ev in rows]) for p in imca.TICKET_PARTS},
            "with_critical": crit, "capped": capped, "indicators": {k: ind(k) for k in ALL}}


def groups(rows, key, min_n, other_title, names=None):
    """Сводки по группам (кафедра, направление). Группы меньше min_n — в одну «Прочие»; если и она мала — скрыта."""
    buckets = {}
    for r, ev in rows:
        buckets.setdefault(key(r), []).append((r, ev))
    out, small = [], []
    for title in sorted(buckets, key=str):
        (out if len(buckets[title]) >= min_n else small).append((title, buckets[title]))
    out = [_summary(t, rs, names) for t, rs in out]
    merged = [x for _, rs in small for x in rs]
    hidden = 0
    if merged and len(merged) >= min_n:
        out.append(_summary(other_title, merged, names))
    else:
        hidden = len(merged)
    return out, hidden


def overall(rows, names=None):
    return _summary("", rows, names)


def ticket_tables(cycle, results, s):
    """Анализ заданий SBA по каждому билету цикла (трудность, различающая способность, надёжность KR-20).
    s — пороги exam_* из «Настроек». Нужен странице анализа заданий и отчёту по программе (надёжность теста)."""
    from exams.analysis import analyse, flags

    tables = []
    for k in cycle.keys.all():
        rows = [r.data.get("answers") or [] for r in results
                if r.resident.direction == k.direction and r.data.get("ticket") == k.number]
        entry = {"key": k, "n": len(rows), "d": None, "items": []}
        if len(rows) >= 2:
            key = [it["key"] for it in k.items]
            choices = [(a + [""] * len(key))[:len(key)] for a in rows]
            matrix = [[1 if c == key[j] else 0 for j, c in enumerate(row)] for row in choices]
            labels = [str(j + 1) for j in range(len(key))]
            d = analyse(labels, matrix, choices, key)
            for it, src in zip(d["items"], k.items):
                it.update({"bank": src["bank"], "code": src["code"], "level": src["level"], "source": src.get("source", "")})
                it["flags"] = flags(it, s)
            entry.update(d=d, items=d["items"], review=sum(1 for it in d["items"] if it["flags"]))
        tables.append(entry)
    return tables
