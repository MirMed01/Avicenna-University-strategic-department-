from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ResidencyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "residency"
    verbose_name = _("Ординатура (IMCA)")
