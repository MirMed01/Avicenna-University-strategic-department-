"""Выгрузить учебный банк IMCA в файлы Word формата комиссии (билет и ключи по каждому направлению)."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from residency import bank


class Command(BaseCommand):
    help = "Учебный банк IMCA → .docx (билет и ключи по направлениям) в указанную папку"

    def add_arguments(self, parser):
        parser.add_argument("folder")

    def handle(self, folder, **opts):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        for d in bank.DIRECTIONS:
            problems = bank.lint(d)
            if problems:
                raise CommandError(f"{d}: задания не прошли проверку правил составления: {problems[:5]}")
            for f in bank.export(d, out):
                self.stdout.write(str(f))
