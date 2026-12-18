from django.urls import path

from . import views

app_name = "residency"
urlpatterns = [
    path("", views.index, name="index"),
    path("residents/", views.residents, name="residents"),
    path("residents/new/", views.resident_form, name="resident_new"),
    path("residents/<int:pk>/edit/", views.resident_form, name="resident_edit"),
    path("residents/import/", views.residents_import, name="residents_import"),
    path("residents/template.xlsx", views.residents_template, name="residents_template"),
    path("cycles/new/", views.cycle_form, name="cycle_new"),
    path("cycles/<int:pk>/", views.cycle, name="cycle"),
    path("cycles/<int:pk>/edit/", views.cycle_form, name="cycle_edit"),
    path("cycles/<int:pk>/upload/", views.results_upload, name="results_upload"),
    path("cycles/<int:pk>/keys/", views.keys_upload, name="keys_upload"),
    path("cycles/<int:pk>/answers-template.xlsx", views.answers_template, name="answers_template"),
    path("cycles/<int:pk>/items/", views.items, name="items"),
    path("results-template.xlsx", views.results_template, name="results_template"),
    path("results/<int:pk>/", views.profile, name="profile"),
    path("results/<int:pk>/plan/", views.plan, name="plan"),
]
