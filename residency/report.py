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
    return [(r, imca.evaluate(r.data, std1, std2, sem1, sem2, s)) for r in results], (std1, set1, std2, set2)


def _summary(title, rows):
    n = len(rows)
    finals = [ev["final"] for _, ev in rows if ev["final"]]
    levels = [sum(1 for f in finals if f["level"] == lv) for lv in (1, 2, 3, 4)]

    def mean(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    def ind(key):
        group = "dirs" if key[0] == "d" else "stages" if key[0] == "e" else "crit"
        return mean([(r.data.get(group) or {}).get(key) for r, _ in rows])

    crit = sum(1 for r, _ in rows if any(((r.data.get(b) or {}).get("critical") or 0) > 0 for b in ("b1", "b2")))
    capped = sum(1 for _, ev in rows if any(ev[b] and ev[b]["capped"] for b in ("b1", "b2")))
    # Разделы Блока II — только если вся группа одного направления (у направлений разные разделы).
    dirs = {r.resident.direction for r, _ in rows}
    sections = []
    if len(dirs) == 1:
        for k, label in SECTIONS.get(dirs.pop(), {}).items():
            sections.append((label, mean([(r.data.get("sections") or {}).get(k) for r, _ in rows])))
    return {"title": title, "n": n, "sections": sections, "levels": levels, "final": mean([f["scaled"] for f in finals]),
            "b1": mean([ev["b1"]["scaled"] for _, ev in rows if ev["b1"]]),
            "b2": mean([ev["b2"]["scaled"] for _, ev in rows if ev["b2"]]),
            "with_critical": crit, "capped": capped, "indicators": {k: ind(k) for k in ALL}}


def groups(rows, key, min_n, other_title):
    """Сводки по группам (кафедра, направление). Группы меньше min_n — в одну «Прочие»; если и она мала — скрыта."""
    buckets = {}
    for r, ev in rows:
        buckets.setdefault(key(r), []).append((r, ev))
    out, small = [], []
    for title in sorted(buckets, key=str):
        (out if len(buckets[title]) >= min_n else small).append((title, buckets[title]))
    out = [_summary(t, rs) for t, rs in out]
    merged = [x for _, rs in small for x in rs]
    hidden = 0
    if merged and len(merged) >= min_n:
        out.append(_summary(other_title, merged))
    else:
        hidden = len(merged)
    return out, hidden


def overall(rows):
    return _summary("", rows)
