from django.urls import path

from . import exam_views, views

app_name = "residency"
urlpatterns = [
    path("", views.index, name="index"),
    path("program/", views.program, name="program"),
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
    path("cycles/<int:pk>/bank/", views.bank_load, name="bank_load"),
    path("cycles/<int:pk>/answers-template.xlsx", views.answers_template, name="answers_template"),
    path("cycles/<int:pk>/items/", views.items, name="items"),
    path("cycles/<int:pk>/texts/", exam_views.texts_upload, name="texts_upload"),
    path("cycles/<int:pk>/online/", exam_views.online_page, name="online"),
    path("cycles/<int:pk>/cards/", exam_views.cards, name="cards"),
    path("cycles/<int:pk>/keys/<int:kid>/edit/", exam_views.key_edit, name="key_edit"),
    path("cycles/<int:pk>/gforms.gs", exam_views.gforms, name="gforms"),
    path("cycles/<int:pk>/marking/", exam_views.marking, name="marking"),
    path("cycles/<int:pk>/marking/<int:blind>/<int:task>/", exam_views.mark_task, name="mark_task"),
    path("results-template.xlsx", views.results_template, name="results_template"),
    path("results/<int:pk>/", views.profile, name="profile"),
    path("results/<int:pk>/plan/", views.plan, name="plan"),
]

exam_urlpatterns = [
    path("", exam_views.exam_entry, name="entry"),
    path("room/", exam_views.exam_room, name="room"),
    path("<str:code>/", exam_views.exam_start, name="start"),
    path("<str:code>/<int:n>/", exam_views.exam_item, name="item"),
    path("<str:code>/finish/", exam_views.exam_finish, name="finish"),
]
