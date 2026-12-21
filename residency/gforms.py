"""Запасной вариант экзамена — Google Формы: сценарий Google Apps Script, который за один запуск создаёт в Google Диске
Центра тест (Google Форму в режиме «Тест») на каждый билет цикла: ФИО, кафедра, год; задания SBA с верным ответом
и баллом; открытые задания — развёрнутым ответом с максимумом баллов (проверяет экзаменатор в Google Формах).

Ключи попадают только в сценарий и в форму на Диске Центра; ординатор видит форму без ключей, если в настройках
формы выключен показ верных ответов (инструкция — в начале сценария).
"""

import json

from .labels import TICKET_PARTS

HEAD = """/*
 * Канон · IMCA — создание Google Форм по билетам цикла «{title}».
 * Как запустить (один раз, ~5 минут):
 *  1. Откройте script.google.com под учётной записью Центра → «Новый проект».
 *  2. Удалите всё в редакторе, вставьте этот файл целиком, нажмите «Сохранить».
 *  3. Вверху выберите функцию createForms → «Выполнить» → разрешите доступ к Google Формам.
 *  4. Ссылки на формы — в «Журнале выполнения» внизу (и формы появятся на Google Диске).
 *  5. В КАЖДОЙ форме: Настройки → Тесты → «Публикация оценок»: «Вручную, после проверки»;
 *     выключите «Пропущенные вопросы» и «Правильные ответы» — иначе ординатор увидит ключ.
 *  6. Ординатору — ссылку только на свой билет (по номеру, поровну между соседями).
 * Файл содержит ключи: не пересылайте его ординаторам.
 */
"""

SCRIPT = """
const DATA = {data};

function createForms() {{
  const out = [];
  DATA.tickets.forEach(function (t) {{
    const form = FormApp.create(DATA.title + " — билет № " + t.number);
    form.setIsQuiz(true);
    form.setDescription(DATA.description);
    form.setCollectEmail(false);
    form.setProgressBar(true);
    form.addTextItem().setTitle("ФИО полностью").setRequired(true);
    if (DATA.departments.length) {{
      form.addListItem().setTitle("Кафедра").setChoiceValues(DATA.departments).setRequired(true);
    }} else {{
      form.addTextItem().setTitle("Кафедра").setRequired(true);
    }}
    form.addMultipleChoiceItem().setTitle("Год обучения").setChoiceValues(["1", "2"]).setRequired(true);
    form.addPageBreakItem().setTitle(DATA.sba_title);
    t.questions.forEach(function (q, i) {{
      const item = form.addMultipleChoiceItem();
      item.setTitle((i + 1) + ". " + q.stem);
      item.setChoices(Object.keys(q.options).map(function (l) {{
        return item.createChoice(l + ". " + q.options[l], l === q.key);
      }}));
      item.setPoints(1).setRequired(true);
    }});
    t.tasks.forEach(function (task) {{
      form.addPageBreakItem().setTitle(task.title).setHelpText(task.text);
      task.questions.forEach(function (q, j) {{
        form.addParagraphTextItem().setTitle((j + 1) + ". " + q.q + " (0–" + q.max + ")").setPoints(q.max);
      }});
    }});
    out.push("Билет № " + t.number + ": " + form.getPublishedUrl() + "\\n   изменить: " + form.getEditUrl());
  }});
  Logger.log(out.join("\\n"));
}}
"""


def _text(blocks):
    lines = []
    for b in blocks:
        if "p" in b:
            lines.append(b["p"])
        for row in b.get("table") or []:
            lines.append(" — ".join(str(c) for c in row))
    return "\n".join(lines)


def script(cycle, keys, departments):
    """Текст сценария .gs по ключам цикла с текстами заданий."""
    tickets = []
    for k in keys:
        tickets.append({
            "number": k.number, "direction": k.direction,
            "questions": [{"stem": q["stem"], "options": q["options"], "key": it["key"]}
                          for q, it in zip(k.questions, k.items)],
            "tasks": [{"title": f"{TICKET_PARTS[t['part']]}. Задание {t['n']}", "text": _text(t.get("blocks") or []),
                       "questions": [{"q": q, "max": a["max"]} for q, a in
                                     zip(t["questions"], (k.refs.get(str(t["n"])) or {}).get("answers") or [{"max": 2}] * 99)]}
                      for t in k.tasks]})
    data = {"title": f"IMCA · {cycle.title}", "sba_title": str(TICKET_PARTS["sba"]), "departments": departments,
            "description": "Независимая оценка качества подготовки ординаторов (Центр). Отвечайте самостоятельно; "
                           "в тестовых заданиях — один наиболее правильный ответ.", "tickets": tickets}
    return HEAD.format(title=cycle.title.replace("*/", "")) + SCRIPT.format(data=json.dumps(data, ensure_ascii=False, indent=1))
