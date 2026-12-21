"""Банк заданий Центра для независимой оценки качества подготовки ординаторов (IMCA): четыре направления,
по нескольку параллельных билетов в формате комиссии — 30 заданий SBA и 11 открытых заданий (CCA 3×5, KFQ 3×3,
INT 3×3, URG 2×4 вопросов по 0–2 балла; максимум 112). Билеты одного направления построены по одной спецификации
(те же разделы и число заданий), поэтому результаты разных билетов сравнимы и складываются в итог программы,
а соседи получают разные билеты.

Билет № 1 — файл направления (`therapy.py`), № 2, № 3 … — файлы `therapy_2.py`, `therapy_3.py` (только SBA и TASKS;
название, разделы, спецификация и источники — из файла направления, свои источники можно добавить в SOURCES).
Банк ведёт Центр, а не оцениваемая кафедра; кафедра только сообщает о медицинской ошибке (docs/БАНК_ЗАДАНИЙ.md).

Правила составления (тестология) проверяет `lint()` — см. там же. Источники — `SOURCES` и `src` у каждого задания.
"""

import random
import re
from importlib import import_module

DIRECTIONS = ("therapy", "surgery", "obgyn", "pediatrics")
LETTERS = "ABCD"
# Раздел билета → (число заданий, вопросов в задании); каждый вопрос 0–2 балла.
LAYOUT = {"cca": (3, 5), "kfq": (3, 3), "int": (3, 3), "urg": (2, 4)}
MAXIMA = {p: float(n * q * 2) for p, (n, q) in LAYOUT.items()}  # 30, 18, 18, 16
POINTS = 2

# Общие источники по тестологии (составление заданий и стандарты) — для документации и титула файла ключей.
TESTOLOGY = [
    "Аванесов В. С. Композиция тестовых заданий. — 3-е изд. — М.: Центр тестирования, 2002.",
    "Челышкова М. Б. Теория и практика конструирования педагогических тестов. — М.: Логос, 2002.",
    "Case S. M., Swanson D. B. Constructing Written Test Questions for the Basic and Clinical Sciences. — 3rd ed. — "
    "Philadelphia: NBME, 2002 (4-е изд. под ред. M. A. Paniagua, K. A. Swygert — NBME, 2016).",
    "Haladyna T. M., Downing S. M., Rodriguez M. C. A review of multiple-choice item-writing guidelines for classroom "
    "assessment // Applied Measurement in Education. — 2002. — Vol. 15, № 3. — P. 309–333.",
]

# Признаки нарушений правил составления в условии и вариантах.
BANNED_OPTIONS = re.compile(r"все (выше)?перечисленн|всё (выше)?перечисленн|ни один из|все ответы|нет верного", re.I)
NEGATIVE_STEM = re.compile(r"\bкроме\b|\bне является\b|\bневерн|\bне относится\b|\bне характерн", re.I)
ABSOLUTE = re.compile(r"\b(всегда|никогда|только|исключительно)\b", re.I)


def module(direction):
    return import_module(f"residency.bank.{direction}")


def variant(direction, number=1):
    """Файл билета № number направления (None, если такого билета нет)."""
    if number == 1:
        return module(direction)
    try:
        return import_module(f"residency.bank.{direction}_{number}")
    except ModuleNotFoundError:
        return None


def numbers(direction):
    """Номера готовых билетов направления: 1, 2, … подряд."""
    out = [1]
    while variant(direction, out[-1] + 1):
        out.append(out[-1] + 1)
    return out


def _keys(direction, n, number=1):
    """Позиции верного ответа: поровну по буквам (8/8/7/7 при 30) в случайном, но постоянном порядке."""
    base = n // len(LETTERS)
    pool = [ch for i, ch in enumerate(LETTERS) for _ in range(base + (1 if i < n - base * len(LETTERS) else 0))]
    random.Random(f"imca-{direction}" + ("" if number == 1 else f"-{number}")).shuffle(pool)
    return pool


def ticket(direction, number=1):
    """Билет направления в виде данных системы: items (ключ), questions (тексты SBA), tasks, refs, maxima, codes."""
    m = module(direction)
    v = variant(direction, number)
    items, questions = [], []
    for i, (q, letter) in enumerate(zip(v.SBA, _keys(direction, len(v.SBA), number))):
        code, level, stem, options, src = q
        right, wrong = options[0], list(options[1:])
        shown = {}
        for ch in LETTERS:
            shown[ch] = right if ch == letter else wrong.pop(0)
        questions.append({"stem": stem, "options": shown})
        items.append({"bank": i + 1, "code": code, "level": level, "key": letter, "answer": right,
                      "source": source_text(m, src)})
    tasks, refs = [], {}
    for t in v.TASKS:
        blocks = [{"p": p} for p in t["text"]]
        if t.get("table"):
            blocks.append({"table": t["table"]})
        tasks.append({"n": t["n"], "part": t["part"], "max": len(t["q"]) * POINTS, "blocks": blocks,
                      "questions": [q for q, _ in t["q"]]})
        refs[str(t["n"])] = {"title": t["title"], "critical": t["critical"], "source": source_text(m, t["src"]),
                             "answers": [{"answer": a, "max": float(POINTS)} for _, a in t["q"]]}
    return {"direction": direction, "items": items, "questions": questions, "tasks": tasks, "refs": refs,
            "maxima": dict(MAXIMA), "codes": dict(m.CODES)}


def source_text(m, src):
    sid, where = src
    return f"{m.SOURCES[sid]} — {where}"


def lint(direction):
    """Проверка правил составления заданий во всех билетах направления; условия не повторяются и между билетами.
    Возвращает список замечаний (пусто — замечаний нет)."""
    out, stems, titles = [], set(), set()
    for number in numbers(direction):
        out += _lint_one(direction, number, stems, titles)
    return out


def _lint_one(direction, number, stems, titles):
    m = module(direction)
    v = variant(direction, number)
    label = direction if number == 1 else f"{direction} билет {number}"
    out = []
    for i, (code, level, stem, options, src) in enumerate(v.SBA, start=1):
        where = f"{label} SBA {i}"
        if code not in m.CODES:
            out.append(f"{where}: раздел {code} нет в спецификации")
        if level not in ("Б", "СР"):
            out.append(f"{where}: уровень сложности {level} — нужен Б или СР")
        if len(options) != len(LETTERS) or len({o.lower() for o in options}) != len(options) or not all(options):
            out.append(f"{where}: нужны {len(LETTERS)} разных непустых варианта")
        if not stem.rstrip().endswith("?"):
            out.append(f"{where}: условие должно заканчиваться вопросом (правило «закрой варианты»)")
        if len(stem.split()) < 8:
            out.append(f"{where}: слишком короткое условие — нужна клиническая ситуация")
        if NEGATIVE_STEM.search(stem):
            out.append(f"{where}: отрицательная формулировка вопроса («кроме», «неверно»)")
        for o in options:
            if BANNED_OPTIONS.search(o):
                out.append(f"{where}: вариант «{o[:30]}…» — запрещённая форма («все перечисленное» и т. п.)")
        if ABSOLUTE.search(options[0]):
            out.append(f"{where}: верный вариант с абсолютным словом (подсказка)")
        if len(options[0]) > 1.6 * max(len(o) for o in options[1:]):
            out.append(f"{where}: верный вариант заметно длиннее неверных (подсказка по длине)")
        if src[0] not in m.SOURCES or not src[1]:
            out.append(f"{where}: не указан источник")
        key = stem.lower()
        if key in stems:
            out.append(f"{where}: условие повторяется")
        stems.add(key)
    counts = {}
    for code, *_ in v.SBA:
        counts[code] = counts.get(code, 0) + 1
    if counts != m.BLUEPRINT:
        out.append(f"{label}: распределение по разделам {counts} не совпадает со спецификацией {m.BLUEPRINT}")
    if len(v.SBA) != 30:
        out.append(f"{label}: заданий SBA {len(v.SBA)}, нужно 30")
    hard = sum(1 for q in v.SBA if q[1] == "СР")
    if not 6 <= hard <= 9:
        out.append(f"{label}: заданий среднего уровня {hard}, нужно 6–9 (как в билетах комиссии)")
    by_part = {}
    seen = []
    for t in v.TASKS:
        where = f"{label} задание {t['n']}"
        seen.append(t["n"])
        if t["text"][0].lower() in titles:
            out.append(f"{where}: клиническая ситуация повторяется")
        titles.add(t["text"][0].lower())
        by_part.setdefault(t["part"], []).append(t)
        if len(t["q"]) != LAYOUT.get(t["part"], (0, -1))[1]:
            out.append(f"{where}: вопросов {len(t['q'])}, по формату нужно {LAYOUT.get(t['part'], (0, '?'))[1]}")
        if not t.get("critical"):
            out.append(f"{where}: не указана критическая ошибка")
        if not all(q.strip() and a.strip() for q, a in t["q"]):
            out.append(f"{where}: у каждого вопроса нужен эталон")
        if t["src"][0] not in m.SOURCES:
            out.append(f"{where}: не указан источник")
        if not t["text"]:
            out.append(f"{where}: нет клинической ситуации")
    for part, (n, _) in LAYOUT.items():
        if len(by_part.get(part, [])) != n:
            out.append(f"{label}: в разделе {part} заданий {len(by_part.get(part, []))}, нужно {n}")
    if seen != list(range(31, 42)):
        out.append(f"{label}: номера открытых заданий должны идти 31–41")
    return out


SECTION_TITLES = (("cca", "II. Клинические ситуационные задачи (CCA)"),
                  ("kfq", "III. Вопросы по ключевым клиническим решениям (KFQ)"),
                  ("int", "IV. Интерпретация диагностических данных (INT)"),
                  ("urg", "V. Неотложные клинические состояния (URG)"))
PART_ROWS = (("SBA — тестовые задания с одним верным ответом", "sba"), ("Клинические ситуационные задачи", "cca"),
             ("KFQ — ключевые клинические решения", "kfq"), ("Интерпретация диагностических данных", "int"),
             ("Неотложные клинические состояния", "urg"))


def export(direction, folder):
    """Два файла Word в формате комиссии со всеми билетами направления: «Экзаменационные билеты» и «Ключи, эталонные
    ответы и критерии оценивания». Их можно напечатать, поправить и загрузить в любой цикл обычным путём."""
    import docx

    m = module(direction)
    all_numbers = numbers(direction)
    # Билеты (экземпляр ординатора)
    d = docx.Document()
    d.add_paragraph("IMCA — Independent Medical Competence Assessment")
    d.add_paragraph("Банк заданий Центра — независимая оценка качества подготовки ординаторов")
    d.add_paragraph(m.TITLE)
    for n in all_numbers:
        t = ticket(direction, n)
        d.add_paragraph(f"ЭКЗАМЕНАЦИОННЫЙ БИЛЕТ № {n}")
        d.add_paragraph("I. Тестовые задания с одним наиболее правильным ответом (SBA)")
        for i, q in enumerate(t["questions"], start=1):
            p = d.add_paragraph(f"{i}. {q['stem']}")
            for ch in LETTERS:
                r = p.add_run()
                r.add_break()
                r.add_text(f"{ch}. {q['options'][ch]}")
        for part, heading in SECTION_TITLES:
            d.add_paragraph(heading)
            for task in t["tasks"]:
                if task["part"] != part:
                    continue
                d.add_paragraph(f"Задание {task['n']}. (Максимум {task['max']} баллов)")
                d.add_paragraph("Клиническая ситуация")
                for b in task["blocks"]:
                    if "p" in b:
                        d.add_paragraph(b["p"])
                    else:
                        tb = d.add_table(rows=0, cols=len(b["table"][0]))
                        for row in b["table"]:
                            cells = tb.add_row().cells
                            for c, v in zip(cells, row):
                                c.text = v
                d.add_paragraph("Вопросы")
                for j, qq in enumerate(task["questions"], start=1):
                    d.add_paragraph(f"{j}. {qq}")
        d.add_paragraph(f"Лист регистрации ответов — билет № {n}")
    tickets = f"{folder}/IMCA_{direction}_билеты.docx"
    d.save(tickets)
    # Ключи
    k = docx.Document()
    k.add_paragraph("IMCA — Independent Medical Competence Assessment")
    k.add_paragraph("КОНФИДЕНЦИАЛЬНО. ДЛЯ ЭКЗАМЕНАЦИОННОЙ КОМИССИИ")
    k.add_paragraph("Ключи, эталонные ответы и критерии оценивания")
    k.add_paragraph(f"{m.TITLE} — банк заданий Центра, билетов: {len(all_numbers)}")
    tb = k.add_table(rows=0, cols=4)
    for row in [("Раздел", "Заданий", "За 1", "Макс.")] + [
            (name, str(30 if p == "sba" else LAYOUT[p][0]), "1" if p == "sba" else str(LAYOUT[p][1] * POINTS),
             "30" if p == "sba" else f"{MAXIMA[p]:g}") for name, p in PART_ROWS]:
        cells = tb.add_row().cells
        for c, v in zip(cells, row):
            c.text = v
    tb = k.add_table(rows=0, cols=2)
    for row in [("Код", "Содержательное направление")] + list(m.CODES.items()):
        cells = tb.add_row().cells
        cells[0].text, cells[1].text = row
    for n in all_numbers:
        t = ticket(direction, n)
        k.add_paragraph(f"БИЛЕТ № {n}. Ключи и эталоны")
        tb = k.add_table(rows=1, cols=6)
        for c, v in zip(tb.rows[0].cells, ("№ билета", "№ банка", "Тема / сложность", "Ответ", "Текст верного ответа", "Источник")):
            c.text = v
        for i, it in enumerate(t["items"], start=1):
            cells = tb.add_row().cells
            for c, v in zip(cells, (str(i), str(it["bank"]), f"{it['code']} / {it['level']}", it["key"], it["answer"], it["source"])):
                c.text = v
        for task in t["tasks"]:
            ref = t["refs"][str(task["n"])]
            k.add_paragraph(f"Задание {task['n']}. {ref['title']} ({task['max']} баллов)")
            k.add_paragraph(f"Источник: {ref['source']}")
            k.add_paragraph(f"Критическая ошибка: {ref['critical']}")
            tb = k.add_table(rows=1, cols=3)
            for c, v in zip(tb.rows[0].cells, ("№ вопроса", "Эталонный ответ", "Баллы")):
                c.text = v
            for j, a in enumerate(ref["answers"], start=1):
                cells = tb.add_row().cells
                cells[0].text, cells[1].text, cells[2].text = str(j), a["answer"], "2 — полный и безопасный; 1 — частичный; 0 — неверный или опасный"
    k.add_paragraph("Источники")
    for s in m.SOURCES.values():
        k.add_paragraph(s)
    k.add_paragraph("Правила составления заданий (тестология)")
    for s in TESTOLOGY:
        k.add_paragraph(s)
    keys = f"{folder}/IMCA_{direction}_ключи.docx"
    k.save(keys)
    return tickets, keys


def load(cycle, direction):
    """Все билеты направления из банка Центра в цикл: ключи, тексты заданий и эталоны. Возвращает номера билетов."""
    from ..models import TicketKey

    nums = numbers(direction)
    for number in nums:
        t = ticket(direction, number)
        TicketKey.objects.update_or_create(cycle=cycle, direction=direction, number=number, defaults={
            "items": t["items"], "maxima": t["maxima"], "codes": t["codes"], "source": "банк заданий Центра",
            "refs": t["refs"], "questions": t["questions"], "tasks": t["tasks"]})
    return nums
