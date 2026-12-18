"""Чтение файлов Excel: список ординаторов от кафедр и выгрузка баллов с платформы тестирования.

Ошибки возвращаются списком понятных строк (номер строки и что не так) — файл принимается только целиком.
"""

from django.utils.translation import gettext as _

COUNT = [f"b{b}_{c}" for b in (1, 2) for c in ("sba", "tasks", "kfq", "case")]
PCT = ["b1_safety", "b2_safety"] + [f"d{i}" for i in range(1, 9)] + [f"e{i}" for i in range(1, 6)] + \
    [f"k{i}" for i in range(1, 8)]
CRITICAL = ["b1_critical", "b2_critical"]
RESULT_COLUMNS = ["code", "lang"] + COUNT[:4] + ["b1_safety", "b1_critical"] + COUNT[4:] + ["b2_safety", "b2_critical"] + \
    [f"d{i}" for i in range(1, 9)] + [f"e{i}" for i in range(1, 6)] + [f"k{i}" for i in range(1, 8)] + ["topics"] + \
    [f"s{i}" for i in range(1, 12)]
SECTIONS = [f"s{i}" for i in range(1, 12)]  # разделы Блока II: смысл — по направлению ординатора (labels.SECTIONS)
REQUIRED = ["code"] + COUNT
MAX_ROWS = 3000


class BadCell(ValueError):
    """Понятное описание ошибки в ячейке (в отличие от ValueError самого float — «не число»)."""


def _rows(ws):
    rows = []
    for row in ws.iter_rows(values_only=True, max_col=len(RESULT_COLUMNS) + 5):
        row = list(row)
        while row and row[-1] in (None, ""):
            row.pop()
        if len(rows) > MAX_ROWS + 2:
            raise ValueError(_("Слишком большой файл: не больше 3000 строк."))
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    return rows


def _num(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, str):
        v = v.strip().replace(",", ".").rstrip("%")
    return float(v)


def parse_results(ws, known_codes, sections=None):
    """[(код, data)], [ошибки]. Строка 1 — коды столбцов, строка 2 — «Максимум» для счётных столбцов.
    known_codes — {код: направление}; sections — {направление: {код раздела: название}}."""
    sections = sections or {}
    rows = _rows(ws)
    errors, out = [], []
    if len(rows) < 3:
        return [], [_("В файле нет строк с результатами: нужны заголовок, строка «Максимум» и хотя бы один ординатор.")]
    head = [str(h or "").strip().lower() for h in rows[0]]
    missing = [c for c in REQUIRED if c not in head]
    if missing:
        return [], [_("Нет столбцов: %(c)s. Скачайте образец файла.") % {"c": ", ".join(missing)}]
    col = {c: head.index(c) for c in RESULT_COLUMNS if c in head}

    def cell(row, c):
        i = col.get(c)
        return row[i] if i is not None and i < len(row) else None

    if str(rows[1][0] if rows[1] else "").strip().lower() not in ("максимум", "max", "ҳадди аксар"):
        return [], [_("Вторая строка должна начинаться словом «Максимум» и содержать максимальные баллы.")]
    maxima = {}
    for c in COUNT:
        try:
            m = _num(cell(rows[1], c))
        except ValueError:
            m = None
        if not m or m <= 0:
            errors.append(_("Строка «Максимум»: нет максимума в столбце %(c)s.") % {"c": c})
        maxima[c] = m
    if errors:
        return [], errors
    seen = set()
    for n, row in enumerate(rows[2:], start=3):
        if not row or all(v in (None, "") for v in row):
            continue
        code = str(cell(row, "code") or "").strip()
        if not code:
            errors.append(_("Строка %(n)s: нет кода ординатора.") % {"n": n})
            continue
        if code in seen:
            errors.append(_("Строка %(n)s: код %(c)s повторяется.") % {"n": n, "c": code})
            continue
        seen.add(code)
        if code not in known_codes:
            errors.append(_("Строка %(n)s: ординатора с кодом %(c)s нет в списке ординаторов.") % {"n": n, "c": code})
            continue
        d = {"lang": str(cell(row, "lang") or "").strip().lower()[:2], "b1": {}, "b2": {}, "dirs": {}, "stages": {},
             "crit": {}, "sections": {}, "topics": str(cell(row, "topics") or "").strip()[:1000]}
        try:
            for c in COUNT:
                v = _num(cell(row, c))
                if v is None or not 0 <= v <= maxima[c]:
                    raise BadCell(_("столбец %(c)s: нужен балл от 0 до %(m)s") % {"c": c, "m": f"{maxima[c]:g}"})
                d[c[:2]][c[3:]] = [v, maxima[c]]
            for c in PCT:
                v = _num(cell(row, c))
                if v is not None and not 0 <= v <= 100:
                    raise BadCell(_("столбец %(c)s: нужен процент от 0 до 100") % {"c": c})
                if c.endswith("_safety"):
                    d[c[:2]]["safety"] = v
                elif v is not None:
                    d[{"d": "dirs", "e": "stages", "k": "crit"}[c[0]]][c] = v
            own = sections.get(known_codes[code], {})
            for c in SECTIONS:
                v = _num(cell(row, c))
                if v is None:
                    continue
                if c not in own:
                    raise BadCell(_("столбец %(c)s: у направления ординатора нет такого раздела Блока II") % {"c": c})
                if not 0 <= v <= 100:
                    raise BadCell(_("столбец %(c)s: нужен процент от 0 до 100") % {"c": c})
                d["sections"][c] = v
            for c in CRITICAL:
                v = _num(cell(row, c))
                if v is not None and (v < 0 or v != int(v)):
                    raise BadCell(_("столбец %(c)s: нужно целое число не меньше 0") % {"c": c})
                d[c[:2]]["critical"] = None if v is None else int(v)
        except ValueError as e:
            msg = str(e) if isinstance(e, BadCell) else _("в ячейке не число")
            errors.append(_("Строка %(n)s (%(c)s): %(e)s.") % {"n": n, "c": code, "e": msg})
            continue
        out.append((code, d))
    return out, errors


RESIDENT_COLUMNS = ["code", "full_name", "department", "specialty", "year", "direction", "curator"]


def parse_residents(ws, departments, directions):
    """[(поля)], [ошибки]. departments: {название или краткое название (в нижнем регистре): кафедра};
    directions: {код или название направления (в нижнем регистре): код}."""
    rows = _rows(ws)
    if len(rows) < 2:
        return [], [_("В файле нет строк с ординаторами.")]
    head = [str(h or "").strip().lower() for h in rows[0]]
    missing = [c for c in RESIDENT_COLUMNS[:6] if c not in head]
    if missing:
        return [], [_("Нет столбцов: %(c)s. Скачайте образец файла.") % {"c": ", ".join(missing)}]
    col = {c: head.index(c) for c in RESIDENT_COLUMNS if c in head}
    out, errors, seen = [], [], set()
    for n, row in enumerate(rows[1:], start=2):
        if not row or all(v in (None, "") for v in row):
            continue
        get = lambda c: str(row[col[c]] if c in col and col[c] < len(row) and row[col[c]] is not None else "").strip()  # noqa: E731
        code, name = get("code"), get("full_name")
        unit = departments.get(get("department").lower())
        direction = directions.get(get("direction").lower())
        year = get("year").split(".")[0]
        problems = []
        if not code or not name:
            problems.append(_("нужны код и ФИО"))
        if code in seen:
            problems.append(_("код повторяется"))
        if unit is None:
            problems.append(_("кафедра «%(d)s» не найдена в структуре") % {"d": get("department")})
        if direction is None:
            problems.append(_("направление «%(d)s» не из списка") % {"d": get("direction")})
        if year not in ("1", "2"):
            problems.append(_("год обучения — 1 или 2"))
        if problems:
            errors.append(_("Строка %(n)s: %(p)s.") % {"n": n, "p": "; ".join(problems)})
            continue
        seen.add(code)
        out.append({"code": code, "full_name": name[:255], "org_unit": unit, "specialty": get("specialty")[:255] or "—",
                    "year": int(year), "direction": direction, "curator": get("curator")[:255]})
    return out, errors


TICKET_OPEN = ["cca", "kfq", "int", "urg"]


def parse_answers(ws, directions, keys):
    """Лист ответов по билетам: code, ticket, 1…N (буквы SBA), cca, kfq, int, urg (баллы), critical, topics.
    directions — {код ординатора: направление}; keys — {(направление, номер билета): TicketKey}.
    Возвращает [(код, data)], [ошибки] — как parse_results: файл принимается только целиком."""
    rows = _rows_wide(ws)
    if len(rows) < 2:
        return [], [_("В файле нет строк с ответами: нужны заголовок и хотя бы один ординатор.")]
    head = [str(h if h is not None else "").strip().lower() for h in rows[0]]
    head = [h[:-2] if h.endswith(".0") else h for h in head]  # Excel хранит «1» как 1.0
    missing = [c for c in ["code", "ticket"] + TICKET_OPEN if c not in head]
    if missing:
        return [], [_("Нет столбцов: %(c)s. Скачайте образец файла на странице цикла.") % {"c": ", ".join(missing)}]
    col = {h: i for i, h in enumerate(head) if h}
    errors, out, seen = [], [], set()
    for n, row in enumerate(rows[1:], start=2):
        if not row or all(v in (None, "") for v in row):
            continue

        def cell(c):
            i = col.get(c)
            return row[i] if i is not None and i < len(row) else None

        code = str(cell("code") or "").strip()
        if not code:
            errors.append(_("Строка %(n)s: нет кода ординатора.") % {"n": n})
            continue
        if code in seen:
            errors.append(_("Строка %(n)s: код %(c)s повторяется.") % {"n": n, "c": code})
            continue
        seen.add(code)
        if code not in directions:
            errors.append(_("Строка %(n)s: ординатора с кодом %(c)s нет в списке ординаторов.") % {"n": n, "c": code})
            continue
        try:
            ticket = _num(cell("ticket"))
            key = keys.get((directions[code], int(ticket))) if ticket is not None and ticket == int(ticket) else None
            if key is None:
                raise BadCell(_("ключ этого билета для направления ординатора не загружен"))
            answers = []
            for i in range(1, len(key.items) + 1):
                a = str(cell(str(i)) or "").strip().upper().translate(str.maketrans("АВСДЕ", "ABCDE"))
                if a not in ("", "A", "B", "C", "D", "E"):
                    raise BadCell(_("задание %(i)s: нужна одна буква A–E или пусто") % {"i": i})
                answers.append(a)
            parts = {}
            for c in TICKET_OPEN:
                v = _num(cell(c))
                mx = float(key.maxima[c])
                if v is None or not 0 <= v <= mx:
                    raise BadCell(_("столбец %(c)s: нужен балл от 0 до %(m)s") % {"c": c, "m": f"{mx:g}"})
                parts[c] = v
            crit = _num(cell("critical"))
            if crit is not None and (crit < 0 or crit != int(crit)):
                raise BadCell(_("столбец critical: нужно целое число не меньше 0"))
        except ValueError as e:
            msg = str(e) if isinstance(e, BadCell) else _("в ячейке не число")
            errors.append(_("Строка %(n)s (%(c)s): %(e)s.") % {"n": n, "c": code, "e": msg})
            continue
        out.append((code, {"ticket": int(ticket), "answers": answers, "parts": parts,
                           "critical": None if crit is None else int(crit),
                           "topics": str(cell("topics") or "").strip()[:1000]}))
    return out, errors


def _rows_wide(ws):
    """Как _rows, но шире: в листе ответов до 100 заданий SBA и столбцы разделов."""
    rows = []
    for row in ws.iter_rows(values_only=True, max_col=120):
        row = list(row)
        while row and row[-1] in (None, ""):
            row.pop()
        if len(rows) > MAX_ROWS + 1:
            raise ValueError(_("Слишком большой файл: не больше 3000 строк."))
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    return rows
