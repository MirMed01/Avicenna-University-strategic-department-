"""Расчёт результатов IMCA по Концепции и Положению (разд. 8–9 Положения): балл блока, перевод в шкалу, уровни,
правило безопасности, пограничный результат, итог. Только арифметика — без базы данных, чтобы проверять тестами.

Веса и пороги берутся из «Настроек» (core/config.py, группа «Ординатура (IMCA)»), стандарты Ангоффа — из цикла.
Шкальные границы уровней 50/70/85 заданы Концепцией (п. 16.4): к ним приводятся любые стандарты.
"""

CUTS = (50, 70, 85)
COMPONENTS = ("sba", "tasks", "kfq", "case")


def pct(got, mx):
    """Процент от максимума; нет максимума — посчитать нельзя (None), а не ноль."""
    if got is None or not mx:
        return None
    return 100.0 * float(got) / float(mx)


def weighted(parts, weights):
    """Взвешенный балл (п. 8.6, 8.8). Нет хотя бы одной части — посчитать нельзя."""
    if any(parts.get(k) is None for k in weights):
        return None
    total = sum(weights.values())
    if not total:
        return None
    return sum(parts[k] * w for k, w in weights.items()) / total


def scale(x, s1, s2, s3):
    """Перевод первичного балла (%) в шкальный 0–100: стандарты S1, S2, S3 → 50, 70, 85 (п. 9.5)."""
    if not (0 < s1 < s2 < s3 < 100):
        raise ValueError("стандарты должны идти по возрастанию: 0 < S1 < S2 < S3 < 100")
    if x < s1:
        y = 50 * x / s1
    elif x < s2:
        y = 50 + 20 * (x - s1) / (s2 - s1)
    elif x < s3:
        y = 70 + 15 * (x - s2) / (s3 - s2)
    else:
        y = 85 + 15 * (x - s3) / (100 - s3)
    return max(0.0, min(100.0, y))


def level_of(y):
    return 1 if y < CUTS[0] else 2 if y < CUTS[1] else 3 if y < CUTS[2] else 4


def block(primary, standards, safety, safety_min, critical, max_critical, sem=None):
    """Результат блока (п. 9.7). Уровень 3–4 — только при субтесте безопасности не ниже минимума и не более
    max_critical критических ошибок; нет данных о безопасности — проверить нельзя, уровень не выше 2."""
    if primary is None:
        return None
    y = scale(primary, *standards)
    lvl, capped = level_of(y), []
    if lvl >= 3:
        if safety is None or critical is None:
            capped.append("no_safety_data")
        else:
            if safety < safety_min:
                capped.append("safety")
            if critical > max_critical:
                capped.append("critical")
        if capped:
            lvl = 2
    borderline = None if sem is None else any(abs(y - c) <= sem for c in CUTS)
    return {"primary": round(primary, 1), "scaled": round(y, 1), "level": lvl, "capped": capped,
            "borderline": borderline}


def final(b1, b2, w1, w2):
    """Итог (п. 9.8): взвешенный шкальный балл; если хотя бы один блок на уровне 1 — итог не выше 2."""
    if not b1 or not b2 or not (w1 + w2):
        return None
    y = (w1 * b1["scaled"] + w2 * b2["scaled"]) / (w1 + w2)
    lvl = level_of(y)
    if min(b1["level"], b2["level"]) == 1:
        lvl = min(lvl, 2)
    return {"scaled": round(y, 1), "level": lvl}


def deficits(indicators, standard, limit=5):
    """Показатели ниже стандарта уровня 3 — самые низкие сначала, не больше limit (Ф-9, разд. 8)."""
    low = sorted(((v, k) for k, v in indicators.items() if v is not None and v < standard))
    return [(k, round(v, 1)) for v, k in low[:limit]]


def evaluate(data, std1, std2, sem1, sem2, s):
    """Всё о результате ординатора: блоки, итог, дефициты. s — настройки IMCA (веса и пороги)."""
    w = {k: float(s[f"imca_w_{k}"]) for k in COMPONENTS}
    out = {}
    for b, std, sem in (("b1", std1, sem1), ("b2", std2, sem2)):
        d = data.get(b) or {}
        parts = {k: pct(*(d.get(k) or (None, None))) for k in COMPONENTS}
        out[b] = block(weighted(parts, w), std, d.get("safety"), float(s["imca_safety_min"]), d.get("critical"),
                       int(s["imca_max_critical"]), sem)
        if out[b]:
            out[b]["parts"] = {k: None if v is None else round(v, 1) for k, v in parts.items()}
            out[b]["safety"], out[b]["critical"] = d.get("safety"), d.get("critical")
    out["final"] = final(out["b1"], out["b2"], float(s["imca_w_block1"]), float(s["imca_w_block2"]))
    # Стандарт уровня 3 для показателей профиля: S2 Блока I — для направлений Блока I, S2 Блока II — для его разделов,
    # среднее S2 двух блоков — для этапов и критериев (они собираются по обоим блокам).
    low = deficits(data.get("dirs") or {}, std1[1], limit=99) + deficits(data.get("sections") or {}, std2[1], limit=99) + \
        deficits({**(data.get("stages") or {}), **(data.get("crit") or {})}, (std1[1] + std2[1]) / 2, limit=99)
    out["deficits"] = sorted(low, key=lambda kv: kv[1])[:5]
    return out


TICKET_PARTS = ("sba", "cca", "kfq", "int", "urg")


def ticket(data, items, maxima, standards, sem, s):
    """Результат по экзаменационному билету (пилотная структура из пяти разделов). Итог — сумма баллов разделов
    в % от максимума, как в ключах билетов; уровень — по стандартам цикла и правилу безопасности (Положение п. 9.7).
    Субтест безопасности — раздел V «Неотложные клинические состояния» (до решения Совета IMCA).
    items — [{"code", "key"}] по порядку заданий SBA; maxima — максимумы открытых разделов."""
    answers = data.get("answers") or []
    right = [1 if j < len(answers) and answers[j] == it["key"] else 0 for j, it in enumerate(items)]
    sections = {}
    for code in dict.fromkeys(it["code"] for it in items):
        idx = [j for j, it in enumerate(items) if it["code"] == code]
        sections[code] = round(100 * sum(right[j] for j in idx) / len(idx), 1)
    given = data.get("parts") or {}
    if any(given.get(p) is None for p in TICKET_PARTS[1:]):
        # Экзамен в системе: тесты проверены, открытые задания ещё у экзаменаторов — итог посчитать нельзя.
        return {"b1": None, "b2": None, "final": None, "sections": sections, "incomplete": True,
                "sba": round(100 * sum(right) / len(items), 1) if items else None,
                "deficits": deficits(sections, standards[1])}
    got = {"sba": float(sum(right)), **{p: float(given[p]) for p in TICKET_PARTS[1:]}}
    mx = {"sba": float(len(items)), **{p: float(maxima[p]) for p in TICKET_PARTS[1:]}}
    total, total_max = sum(got.values()), sum(mx.values())
    parts = {p: round(100 * got[p] / mx[p], 1) if mx[p] else None for p in TICKET_PARTS}
    res = block(pct(total, total_max), standards, parts["urg"], float(s["imca_safety_min"]), data.get("critical"),
                int(s["imca_max_critical"]), sem)
    res.update({"parts": parts, "points": got, "maxima": mx, "total": total, "total_max": total_max,
                "safety": parts["urg"], "critical": data.get("critical")})
    low = deficits(sections, standards[1], limit=99) + deficits({p: v for p, v in parts.items()}, standards[1], limit=99)
    return {"b1": None, "b2": res, "final": {"scaled": res["scaled"], "level": res["level"]},
            "sections": sections, "deficits": sorted(low, key=lambda kv: kv[1])[:5]}
