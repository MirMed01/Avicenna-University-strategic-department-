"""Чтение файла ключей экзаменационных билетов IMCA (.docx, формат «Ключи, эталонные ответы и критерии оценивания»).

Из файла берутся только: направление, максимумы пяти разделов, коды спецификации (blueprint) и по каждому билету —
буквы верных ответов SBA с номером банка, кодом раздела и сложностью. Тексты заданий и эталоны не сохраняются.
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
    direction = None
    for p in doc.paragraphs[:12]:
        low = p.text.lower()
        for word, code in DIRECTION_WORDS:
            if word in low:
                direction = code
                break
        if direction:
            break
    if not direction:
        raise KeyFileError(_("В начале файла не найдено направление (терапия, акушерство и гинекология, хирургия, педиатрия)."))
    maxima, codes, tickets, current = {}, {}, {}, None
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            text = "".join(t.text or "" for t in el.iter(qn("w:t")))
            m = re.match(r"\s*БИЛЕТ\s*№\s*(\d+)", text, re.I)
            if m:
                current = int(m.group(1))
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
                              "level": topic[1] if len(topic) > 1 else "", "key": letter})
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
    return {"direction": direction, "maxima": {p: maxima[p] for p in OPEN_PARTS}, "codes": codes, "tickets": tickets}
