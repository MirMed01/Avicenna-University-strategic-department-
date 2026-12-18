"""Политика безопасности содержимого (ASVS 14.4.3): браузер выполняет только скрипты и стили с нашего адреса.

Скрипт один — static/exam.js (таймер и автосохранение на страницах экзамена, свой файл); стили — свой файл и атрибуты style в шаблонах; картинки QR и значки — встроенные.
"""

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def content_security_policy(get_response):
    def middleware(request):
        response = get_response(request)
        response.setdefault("Content-Security-Policy", CSP)
        return response

    return middleware


def setup_required(get_response):
    """Vercel: пока в настройках проекта чего-то не хватает — вместо сайта понятная страница со списком (без базы данных)."""
    from django.conf import settings

    def middleware(request):
        if settings.SETUP_MISSING:
            from django.http import HttpResponse
            from django.template.loader import render_to_string

            html = render_to_string("setup_missing.html", {"missing": settings.SETUP_MISSING,
                                                                "similar": settings.SETUP_DB_SIMILAR,
                                                                "env": settings.SETUP_ENV, "kanon_names": settings.SETUP_KANON_NAMES})
            return HttpResponse(html, status=503)
        return get_response(request)

    return middleware
