"""Банк заданий Центра IMCA: правила составления (тестология) во всех параллельных билетах, формат комиссии,
выгрузка в Word и обратное чтение всех билетов."""

import tempfile

from django.test import SimpleTestCase

from residency import bank, keys


class BankRulesTests(SimpleTestCase):
    def test_all_directions_follow_item_writing_rules(self):
        for d in bank.DIRECTIONS:
            with self.subTest(direction=d):
                self.assertEqual(bank.lint(d), [])

    def test_parallel_tickets_follow_one_blueprint(self):
        # Независимая оценка программы: у каждого направления несколько билетов одной спецификации,
        # чтобы соседи получали разные билеты, а итог по разделам складывался.
        for d in bank.DIRECTIONS:
            m = bank.module(d)
            self.assertGreaterEqual(len(bank.numbers(d)), 3, d)
            for n in bank.numbers(d):
                t = bank.ticket(d, n)
                counts = {}
                for it in t["items"]:
                    counts[it["code"]] = counts.get(it["code"], 0) + 1
                self.assertEqual(counts, m.BLUEPRINT, (d, n))
            stems = [q["stem"] for n in bank.numbers(d) for q in bank.ticket(d, n)["questions"]]
            self.assertEqual(len(stems), len(set(stems)), d)

    def test_lint_catches_repeat_between_tickets(self):
        v = bank.variant("therapy", 2)
        saved = v.SBA[0]
        try:
            v.SBA[0] = (saved[0], saved[1], bank.module("therapy").SBA[0][2], saved[3], saved[4])
            self.assertIn("повторяется", " ".join(bank.lint("therapy")))
        finally:
            v.SBA[0] = saved

    def test_keys_balanced_and_sources_given(self):
        for d, n in [(d, n) for d in bank.DIRECTIONS for n in bank.numbers(d)]:
            t = bank.ticket(d, n)
            letters = [it["key"] for it in t["items"]]
            self.assertEqual(sorted(letters.count(x) for x in "ABCD"), [7, 7, 8, 8], d)
            self.assertTrue(all(it["source"] for it in t["items"]))
            self.assertTrue(all(r["source"] and r["critical"] for r in t["refs"].values()))
            self.assertEqual(t["maxima"], {"cca": 30.0, "kfq": 18.0, "int": 18.0, "urg": 16.0})
            # верный вариант стоит на месте ключа
            for q, it in zip(t["questions"], t["items"]):
                self.assertEqual(q["options"][it["key"]], it["answer"])

    def test_lint_catches_rule_breaks(self):
        m = bank.module("therapy")
        saved = list(m.SBA)
        try:
            code, level, stem, options, src = m.SBA[0]
            m.SBA[0] = (code, level, "Все утверждения верны, кроме одного.",
                        ["Ответ, который заметно длиннее всех остальных вариантов вместе взятых", "Все перечисленное", "Б", "В"],
                        ("NOPE", ""))
            text = " ".join(bank.lint("therapy"))
            for part in ("вопросом", "отрицательная", "запрещённая", "длиннее", "источник"):
                self.assertIn(part, text)
        finally:
            m.SBA[:] = saved

    def test_export_reads_back_in_commission_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            for d in bank.DIRECTIONS:
                tickets, key_file = bank.export(d, tmp)
                with open(key_file, "rb") as f:
                    k = keys.parse(f)
                with open(tickets, "rb") as f:
                    t = keys.parse_tickets(f)
                self.assertEqual((k["direction"], t["direction"]), (d, d))
                self.assertEqual(sorted(k["tickets"]), bank.numbers(d))
                for n in bank.numbers(d):
                    self.assertEqual(keys.check(t["tickets"][n], k["tickets"][n]), [])
                    self.assertEqual(keys.check_tasks(t["tasks"][n], k["refs"][n], k["maxima"]), [])
                    self.assertEqual([x["key"] for x in k["tickets"][n]], [x["key"] for x in bank.ticket(d, n)["items"]])
