"""Ординатура: список ординаторов по кафедрам и циклы независимой оценки IMCA.

Экзамен проходит на платформе тестирования (Moodle, TAO — Концепция п. 14.4); «Канон» принимает выгрузку баллов,
считает уровни по Положению и показывает профиль (Ф-9) и групповые отчёты. Задания и ключи здесь не хранятся.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Resident(models.Model):
    class Direction(models.TextChoices):
        THERAPY = "therapy", _("Терапия (внутренние болезни)")
        OBGYN = "obgyn", _("Акушерство и гинекология")
        SURGERY = "surgery", _("Общая хирургия")
        PEDIATRICS = "pediatrics", _("Педиатрия")

    code = models.CharField(_("код ординатора"), max_length=50, unique=True,
                            help_text=_("Логин на платформе тестирования — по нему программа узнаёт ординатора в выгрузке."))
    full_name = models.CharField(_("ФИО"), max_length=255)
    org_unit = models.ForeignKey("org.OrgUnit", verbose_name=_("кафедра"), on_delete=models.PROTECT, related_name="residents")
    specialty = models.CharField(_("специальность ординатуры"), max_length=255)
    year = models.PositiveSmallIntegerField(_("год обучения"), choices=[(1, _("1-й год")), (2, _("2-й год"))], default=1)
    direction = models.CharField(_("направление Блока II"), max_length=20, choices=Direction.choices,
                                 help_text=_("По перечню Совета IMCA: узкие специальности — по базовому направлению "
                                             "(кардиология → терапия, неонатология → педиатрия и т. п.)."))
    curator = models.CharField(_("клинический куратор"), max_length=255, blank=True)
    is_active = models.BooleanField(_("обучается"), default=True)

    class Meta:
        ordering = ["org_unit__name", "full_name"]
        verbose_name = _("ординатор")
        verbose_name_plural = _("ординаторы")

    def __str__(self):
        return self.full_name


def _std(label):
    return models.DecimalField(label, max_digits=5, decimal_places=2, null=True, blank=True)


class Cycle(models.Model):
    """Цикл оценивания. Стандарты Ангоффа (S1–S3, % первичного балла) вносятся после работы панели;
    пока они пусты, действуют предварительные ориентиры из «Настроек» (Положение п. 9.1)."""

    class Kind(models.TextChoices):
        PLATFORM = "platform", _("Платформа тестирования: два блока, веса по Положению")
        TICKET = "ticket", _("Экзаменационные билеты: пять разделов, сумма баллов")

    title = models.CharField(_("название цикла"), max_length=255)
    kind = models.CharField(_("формат экзамена"), max_length=10, choices=Kind.choices, default=Kind.PLATFORM,
                            help_text=_("Билеты: ключи загружаются из файла ключей (.docx), ответы ординаторов — из Excel. "
                                        "Формат нельзя менять, когда результаты уже загружены."))
    exam_date = models.DateField(_("день экзамена (Д)"))
    b1_s1 = _std(_("Блок I: стандарт S1 (граница уровней 1–2), %"))
    b1_s2 = _std(_("Блок I: стандарт S2 (граница уровней 2–3), %"))
    b1_s3 = _std(_("Блок I: стандарт S3 (граница уровней 3–4), %"))
    b2_s1 = _std(_("Блок II: стандарт S1, %"))
    b2_s2 = _std(_("Блок II: стандарт S2, %"))
    b2_s3 = _std(_("Блок II: стандарт S3, %"))
    sem1 = _std(_("Блок I: стандартная ошибка измерения (шкальные баллы)"))
    sem2 = _std(_("Блок II: стандартная ошибка измерения (шкальные баллы)"))
    note = models.TextField(_("примечание"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-exam_date", "-id"]
        verbose_name = _("цикл IMCA")
        verbose_name_plural = _("циклы IMCA")

    def __str__(self):
        return f"{self.title} — {self.exam_date:%d.%m.%Y}"

    def standards(self, block, s):
        """(S1, S2, S3) блока и признак «установлены панелью» (иначе — предварительные ориентиры)."""
        vals = [getattr(self, f"b{block}_s{i}") for i in (1, 2, 3)]
        if all(v is not None for v in vals):
            return tuple(float(v) for v in vals), True
        return (float(s["imca_s1"]), float(s["imca_s2"]), float(s["imca_s3"])), False


class Result(models.Model):
    """Баллы одного ординатора за цикл — как их выгрузила платформа тестирования (data), без текста заданий."""

    cycle = models.ForeignKey(Cycle, on_delete=models.CASCADE, related_name="results")
    resident = models.ForeignKey(Resident, on_delete=models.PROTECT, related_name="results")
    data = models.JSONField(default=dict, editable=False)
    plan = models.TextField(_("рекомендации и план развития (куратор)"), blank=True,
                            help_text=_("Темы, источники, формы обучения, срок повторной оценки (форма Ф-10)."))

    class Meta:
        unique_together = [("cycle", "resident")]
        verbose_name = _("результат IMCA")
        verbose_name_plural = _("результаты IMCA")

    def __str__(self):
        return f"{self.resident} — {self.cycle}"


class TicketKey(models.Model):
    """Ключ одного билета: только буквы верных ответов SBA, коды разделов и максимумы — без текста заданий.
    Конфиденциально: видит только Центр (страница анализа заданий)."""

    cycle = models.ForeignKey(Cycle, on_delete=models.CASCADE, related_name="keys")
    direction = models.CharField(_("направление"), max_length=20, choices=Resident.Direction.choices)
    number = models.PositiveSmallIntegerField(_("номер билета"))
    items = models.JSONField(default=list)  # [{"bank": 47, "code": "НСТ", "level": "Б", "key": "D"}, …] — по порядку в билете
    maxima = models.JSONField(default=dict)  # {"cca": 30, "kfq": 18, "int": 18, "urg": 16}
    codes = models.JSONField(default=dict)  # {"НСТ": "Неотложные состояния", …} — спецификация (blueprint)
    source = models.CharField(_("файл"), max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["direction", "number"]
        unique_together = [("cycle", "direction", "number")]
        verbose_name = _("ключ билета")
        verbose_name_plural = _("ключи билетов")

    def __str__(self):
        return f"{self.get_direction_display()}, № {self.number}"
