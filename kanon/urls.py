from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from accounts.urls import login_view
from core import views as core_views
from feedback.urls import public_urlpatterns
from residency.urls import exam_urlpatterns

admin.site.site_header = "Канон — администрирование"

urlpatterns = [
    path("", core_views.home, name="home"),
    path("journal/", core_views.journal, name="journal"),
    path("settings/", core_views.settings_page, name="settings"),
    path("health/", core_views.health, name="health"),
    path("login/", login_view, name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/", include("accounts.urls")),
    path("structure/", include("org.urls")),
    path("norms/", include("norms.urls")),
    path("portfolio/", include("portfolio.urls")),
    path("instruments/", include("instruments.urls")),
    path("inspections/", include("inspections.urls")),
    path("plans/", include("capa.urls")),
    path("feedback/", include("feedback.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("accreditation/", include("accreditation.urls")),
    path("processes/", include("processes.urls")),
    path("exams/", include("exams.urls")),
    path("management/", include("management.urls")),
    path("residency/", include("residency.urls")),
    # Своё имя приложения: иначе ссылки меню «feedback:…» на этих страницах искались бы среди адресов студентов.
    path("s/", include((public_urlpatterns, "student"), namespace="student")),
    # Экзамен ординаторов в системе по личному коду (без входа).
    path("e/", include((exam_urlpatterns, "exam"), namespace="exam")),
    path("i18n/", include("django.conf.urls.i18n")),
    # Вход в служебный раздел — через общую страницу входа с защитой от подбора пароля.
    path("admin/login/", RedirectView.as_view(url="/login/", query_string=True)),
    path("admin/", admin.site.urls),
]
