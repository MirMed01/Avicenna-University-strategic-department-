"""Чтение файла ключей экзаменационных билетов IMCA (.docx, формат «Ключи, эталонные ответы и критерии оценивания»).

Из файла ключей берутся только: направление, максимумы пяти разделов, коды спецификации (blueprint) и по каждому
билету — буквы верных ответов SBA с номером банка, кодом раздела, сложностью и текстом верного варианта (для сверки
с билетом), а также эталоны открытых заданий (refs) — для слепой проверки экзаменаторами в системе.

Из файла билетов (экземпляр ординатора) берутся тексты заданий SBA и вариантов — для экзамена в системе
(parse_tickets). Конфиденциально: хранится только в базе, в репозиторий не попадает.
"""

import re

from django.utils.translation import gettext as _

PARTS = ("sba", "cca", "kfq", "int", "urg")
OPEN_PARTS = PARTS[1:]
# Начало названия строки в таблице «Раздел | Заданий | За 1 | Макс.» → раздел билета.
PART_PREFIX = (("sba", "sba"), ("клинич", "cca"), ("kfq", "kfq"), ("интерпрет", "int"), ("неотлож", "urg"))
DIRECTION_WORDS = (("терап", "therapy"), ("акушер", "obgyn"), ("хирург", "surgery"), ("педиатр", "pediatrics"))
LETTERS = set("ABCDE")
_CYR = str.maketrans("АВСДЕ", "ABCDE")  # кириллические буквы, набранные вместо латинских


class KeyFileError(ValueError):
    pass


def _cells(table):
    return [[c.text.strip() for c in row.cells] for row in table.rows]


def _num(text):
    m = re.search(r"\d+(?:[.,]\d+)?", text or "")
    return float(m.group().replace(",", ".")) if m else None


def parse(fileobj):
    """{"direction", "maxima", "codes", "tickets": {номер: [задания]}}; ошибки — KeyFileError с понятным текстом."""
    import docx
    from docx.oxml.ns import qn
    from docx.table import Table

    try:
        doc = docx.Document(fileobj)
    except Exception as e:
        raise KeyFileError(_("Не удалось прочитать файл. Нужен файл ключей в формате Word (.docx).")) from e
    direction = _direction(doc)
    if not direction:
        raise KeyFileError(_("В начале файла не найдено направление (терапия, акушерство и гинекология, хирургия, педиатрия)."))
    maxima, codes, tickets, refs, current, task = {}, {}, {}, {}, None, None
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            text = "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()
            m = re.match(r"БИЛЕТ\s*№\s*(\d+)", text, re.I)
            if m:
                current, task = int(m.group(1)), None
            m = re.match(r"Задание\s+(\d+)\.\s*(.*)", text)
            if m and current is not None:
                task = int(m.group(1))
                title = re.sub(r"\s*\(\d+\s*балл\w*\)\s*$", "", m.group(2)).strip()
                refs.setdefault(current, {})[task] = {"title": title, "critical": "", "answers": []}
            if text.lower().startswith("критическая ошибка") and task is not None:
                refs[current][task]["critical"] = text.split(":", 1)[-1].strip()
            continue
        if el.tag != qn("w:tbl"):
            continue
        rows = _cells(Table(el, doc))
        if not rows:
            continue
        head = [h.lower() for h in rows[0]]
        if head[:1] == ["раздел"] and any(h.startswith("макс") for h in head):
            col = next(i for i, h in enumerate(head) if h.startswith("макс"))
            for row in rows[1:]:
                name = row[0].lower()
                for prefix, part in PART_PREFIX:
                    if name.startswith(prefix):
                        maxima[part] = _num(row[col] if col < len(row) else "")
        elif head[:1] == ["код"]:
            for row in rows[1:]:
                if row[0] and len(row) > 1:
                    codes[row[0]] = row[1]
        elif head[:1] == ["№ вопроса"] and task is not None:
            for row in rows[1:]:
                if row and row[0]:
                    points = [_num(x) for x in re.findall(r"\d+", row[2] if len(row) > 2 else "")]
                    refs[current][task]["answers"].append({"answer": row[1] if len(row) > 1 else "",
                                                           "max": max(points) if points else 2})
        elif head[:1] == ["№ билета"]:
            if current is None:
                raise KeyFileError(_("Таблица ключа SBA стоит раньше заголовка «БИЛЕТ № …»."))
            items = []
            for row in rows[1:]:
                if len(row) < 4 or not row[0]:
                    continue
                topic = [x.strip() for x in row[2].split("/")]
                letter = row[3].strip().upper().translate(_CYR)
                if letter not in LETTERS:
                    raise KeyFileError(_("Билет № %(t)s, задание %(n)s: ответ «%(a)s» — нужна одна буква A–E.")
                                    % {"t": current, "n": row[0], "a": row[3]})
                items.append({"bank": int(_num(row[1]) or 0), "code": topic[0] if topic else "",
                              "level": topic[1] if len(topic) > 1 else "", "key": letter,
                              "answer": row[4] if len(row) > 4 else ""})  # текст верного варианта — для сверки с билетом
            tickets[current] = items
    missing = [p for p in OPEN_PARTS + ("sba",) if not maxima.get(p)]
    if missing:
        raise KeyFileError(_("В таблице «Раздел | Заданий | За 1 | Макс.» нет максимума для: %(p)s.") % {"p": ", ".join(missing)})
    if not tickets:
        raise KeyFileError(_("Не найдено ни одного билета: нужны заголовки «БИЛЕТ № …» и таблицы «№ билета | № банка | Тема / сложность | Ответ»."))
    for n, items in tickets.items():
        if len(items) != int(maxima["sba"]):
            raise KeyFileError(_("Билет № %(t)s: в ключе %(k)s заданий SBA, а по таблице разделов — %(m)s.")
                            % {"t": n, "k": len(items), "m": int(maxima["sba"])})
    return {"direction": direction, "maxima": {p: maxima[p] for p in OPEN_PARTS}, "codes": codes, "tickets": tickets,
            "refs": refs}


def _direction(doc):
    for p in doc.paragraphs[:12]:
        low = p.text.lower()
        for word, code in DIRECTION_WORDS:
            if word in low:
                return code
    return None


OPTION = re.compile(r"^\s*([A-EА-Е])[.)]\s*(.+)$")


SECTION_PART = (("II", "cca"), ("III", "kfq"), ("IV", "int"), ("V", "urg"))


def parse_tickets(fileobj):
    """Файл экзаменационных билетов (.docx, экземпляр ординатора):
    {"direction", "tickets": {номер: [задания SBA]}, "tasks": {номер: [открытые задания]}}.
    Задание SBA — абзац «N. условие», затем строки «A. …», «B. …» (раздел I).
    Открытое задание — заголовок «Задание N. (Максимум X баллов)», текст ситуации и таблицы, «Вопросы», «1. …»."""
    import docx
    from docx.oxml.ns import qn
    from docx.table import Table

    try:
        doc = docx.Document(fileobj)
    except Exception as e:
        raise KeyFileError(_("Не удалось прочитать файл. Нужен файл билетов в формате Word (.docx).")) from e
    direction = _direction(doc)
    if not direction:
        raise KeyFileError(_("В начале файла не найдено направление (терапия, акушерство и гинекология, хирургия, педиатрия)."))
    tickets, tasks, current, section, task, in_questions = {}, {}, None, None, None, False
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:tbl"):
            if task is not None and not in_questions:
                task["blocks"].append({"table": _cells(Table(el, doc))})
            continue
        if el.tag != qn("w:p"):
            continue
        text = _plain(el, qn)
        m = re.match(r"(?:ЭКЗАМЕНАЦИОННЫЙ\s+)?БИЛЕТ\s*№\s*(\d+)", text, re.I)
        if m:
            current, section, task = int(m.group(1)), None, None
            continue
        if text.startswith("Лист регистрации"):
            section, task = None, None
            continue
        m = re.match(r"(I|II|III|IV|V)\.\s", text)
        if m and current is not None:
            section, task = m.group(1), None
            continue
        if current is None or section is None:
            continue
        if section == "I":
            m = re.match(r"(\d+)\.\s*(.*)", text, re.S)
            if m:
                tickets.setdefault(current, []).append(_sba(m.group(2), current, m.group(1)))
            continue
        m = re.match(r"Задание\s+(\d+)\.\s*\(Максимум\s+(\d+)", text)
        if m:
            task = {"n": int(m.group(1)), "part": dict(SECTION_PART)[section], "max": int(m.group(2)),
                    "blocks": [], "questions": []}
            tasks.setdefault(current, []).append(task)
            in_questions = False
            continue
        if task is None or not text or text.startswith("Заданий:"):
            continue
        if text == "Вопросы":
            in_questions = True
        elif in_questions and re.match(r"\d+\.\s", text):
            task["questions"].append(re.sub(r"^\d+\.\s*", "", text))
        elif text != "Клиническая ситуация":
            task["blocks"].append({"p": text})
    if not tickets:
        raise KeyFileError(_("Не найдено ни одного задания SBA: нужны «ЭКЗАМЕНАЦИОННЫЙ БИЛЕТ № …» и раздел «I. …»."))
    for n, ts in tasks.items():
        for tk in ts:
            if not tk["questions"]:
                raise KeyFileError(_("Билет № %(t)s, задание %(n)s: не найдены вопросы (абзац «Вопросы», затем «1. …»).")
                                   % {"t": n, "n": tk["n"]})
    return {"direction": direction, "tickets": tickets, "tasks": tasks}


def _plain(el, qn):
    """Текст абзаца с переносами строк (w:br) — python-docx отдаёт их как \\n."""
    out = []
    for node in el.iter(qn("w:t"), qn("w:br"), qn("w:tab")):
        out.append(node.text or "" if node.tag == qn("w:t") else "\n" if node.tag == qn("w:br") else " ")
    return "".join(out).strip()


def _sba(body, ticket, number):
    lines = [ln.strip() for ln in body.split("\n") if ln.strip()]
    options, stem = {}, []
    for ln in lines:
        o = OPTION.match(ln)
        if o and (options or len(ln) > 2):
            options[o.group(1).translate(_CYR)] = o.group(2).strip()
        elif options:  # продолжение текста варианта
            last = list(options)[-1]
            options[last] += " " + ln
        else:
            stem.append(ln)
    if len(options) < 2:
        raise KeyFileError(_("Билет № %(t)s, задание %(n)s: не найдены варианты ответа (строки «A. …», «B. …»).")
                           % {"t": ticket, "n": number})
    return {"stem": "\n".join(stem), "options": options}


def check_tasks(tasks, refs, maxima):
    """Сверка открытых заданий билета с ключом: эталон на каждый вопрос, сумма баллов по разделам."""
    problems, by_part = [], {}
    for tk in tasks:
        ref = refs.get(tk["n"])
        if not ref:
            problems.append(_("задание %(n)s: в ключе нет эталонов") % {"n": tk["n"]})
            continue
        if len(ref["answers"]) != len(tk["questions"]):
            problems.append(_("задание %(n)s: вопросов в билете %(q)s, эталонов в ключе %(k)s")
                            % {"n": tk["n"], "q": len(tk["questions"]), "k": len(ref["answers"])})
        by_part[tk["part"]] = by_part.get(tk["part"], 0) + sum(a["max"] for a in ref["answers"])
    for part, mx in maxima.items():
        if by_part.get(part, 0) != float(mx):
            problems.append(_("раздел %(p)s: сумма баллов эталонов %(s)s, а максимум раздела %(m)s")
                            % {"p": part, "s": f"{by_part.get(part, 0):g}", "m": f"{float(mx):g}"})
    return problems


def _same(a, b):
    norm = lambda s: re.sub(r"[\s.;,]+", " ", (s or "").lower()).strip()  # noqa: E731
    return norm(a) == norm(b)


def check(questions, items):
    """Сверка билета с ключом: число заданий и текст верного варианта. Возвращает список расхождений."""
    problems = []
    if len(questions) != len(items):
        problems.append(_("в билете %(q)s заданий SBA, в ключе — %(k)s") % {"q": len(questions), "k": len(items)})
        return problems
    for n, (q, it) in enumerate(zip(questions, items), start=1):
        if it["key"] not in q["options"]:
            problems.append(_("задание %(n)s: в билете нет варианта %(a)s") % {"n": n, "a": it["key"]})
        elif it.get("answer") and not _same(q["options"][it["key"]], it["answer"]):
            problems.append(_("задание %(n)s: вариант %(a)s в билете не совпадает с верным ответом в ключе")
                            % {"n": n, "a": it["key"]})
    return problems
