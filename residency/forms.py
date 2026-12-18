from django import forms
from django.utils.translation import gettext_lazy as _

from org.models import OrgUnit

from .models import Cycle, Resident, Result


class ResidentForm(forms.ModelForm):
    class Meta:
        model = Resident
        fields = ["code", "full_name", "org_unit", "specialty", "year", "direction", "curator", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["org_unit"].queryset = OrgUnit.objects.filter(kind=OrgUnit.Kind.DEPARTMENT, is_active=True).order_by("name")


class CycleForm(forms.ModelForm):
    class Meta:
        model = Cycle
        fields = ["title", "kind", "exam_date", "b1_s1", "b1_s2", "b1_s3", "b2_s1", "b2_s2", "b2_s3", "sem1", "sem2", "note"]
        widgets = {"exam_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "note": forms.Textarea(attrs={"rows": 2})}

    def clean(self):
        data = super().clean()
        if self.instance.pk and "kind" in self.changed_data and self.instance.results.exists():
            self.add_error("kind", _("Результаты уже загружены — формат экзамена менять нельзя. Создайте новый цикл."))
        for b in (1, 2):
            vals = [data.get(f"b{b}_s{i}") for i in (1, 2, 3)]
            if any(v is not None for v in vals):
                if any(v is None for v in vals) or not (0 < vals[0] < vals[1] < vals[2] < 100):
                    self.add_error(f"b{b}_s1", _("Заполните все три стандарта блока по возрастанию: 0 < S1 < S2 < S3 < 100 — "
                                                 "или оставьте все три пустыми (тогда действуют предварительные ориентиры)."))
        return data


class UploadForm(forms.Form):
    file = forms.FileField(label=_("Файл Excel (.xlsx)"))

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError(_("Нужен файл Excel в формате .xlsx."))
        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError(_("Файл больше 5 МБ."))
        return f


class KeyUploadForm(forms.Form):
    file = forms.FileField(label=_("Файл ключей (.docx)"))

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".docx"):
            raise forms.ValidationError(_("Нужен файл Word в формате .docx."))
        if f.size > 10 * 1024 * 1024:
            raise forms.ValidationError(_("Файл больше 10 МБ."))
        return f


class PlanForm(forms.ModelForm):
    class Meta:
        model = Result
        fields = ["plan"]
        widgets = {"plan": forms.Textarea(attrs={"rows": 6})}
