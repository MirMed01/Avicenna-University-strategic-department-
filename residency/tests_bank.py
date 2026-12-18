"""Учебный банк заданий IMCA: правила составления (тестология), формат комиссии, выгрузка в Word и обратное чтение,
использование в экзамене в системе."""

import tempfile

from django.test import SimpleTestCase

from residency import bank, keys


class BankRulesTests(SimpleTestCase):
    def test_all_directions_follow_item_writing_rules(self):
        for d in bank.DIRECTIONS:
            with self.subTest(direction=d):
                self.assertEqual(bank.lint(d), [])

    def test_keys_balanced_and_sources_given(self):
        for d in bank.DIRECTIONS:
            t = bank.ticket(d)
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
                self.assertEqual(keys.check(t["tickets"][1], k["tickets"][1]), [])
                self.assertEqual(keys.check_tasks(t["tasks"][1], k["refs"][1], k["maxima"]), [])
                self.assertEqual([x["key"] for x in k["tickets"][1]], [x["key"] for x in bank.ticket(d)["items"]])
