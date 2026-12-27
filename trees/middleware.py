"""Middleware for optional entire-site login protection on private deployments."""

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.db.utils import OperationalError, ProgrammingError
from django.urls import NoReverseMatch, reverse


PUBLIC_EXACT_PATHS = (
    '/robots.txt',
    '/sitemap.xml',
)

PUBLIC_AUTH_PREFIXES = (
    '/login/',
    '/logout/',
    '/password_reset/',
    '/reset/',
    '/register/',
    '/activate/',
    '/accounts/',
    '/admin/login/',
    '/i18n/',
)


def is_site_login_required():
    """Return True if the deployment requires login site-wide via env or Website.require_login."""
    if getattr(settings, 'REQUIRE_LOGIN', False):
        return True
    try:
        from .models import Website
        val = Website.objects.order_by('id').values_list('require_login', flat=True).first()
        return bool(val)
    except (OperationalError, ProgrammingError):
        return False


def _is_exempt_path(path):
    static_url = getattr(settings, 'STATIC_URL', '/static/') or '/static/'
    if not static_url.startswith('/'):
        static_url = '/' + static_url
    if path.startswith(static_url):
        return True

    if getattr(settings, 'DEBUG', False) and path.startswith('/__debug__/'):
        return True

    if path in PUBLIC_EXACT_PATHS:
        return True

    for prefix in PUBLIC_AUTH_PREFIXES:
        if path.startswith(prefix):
            return True

    try:
        login_path = reverse(settings.LOGIN_URL)
        if login_path and path.startswith(login_path):
            return True
    except NoReverseMatch:
        if isinstance(settings.LOGIN_URL, str) and settings.LOGIN_URL.startswith('/'):
            if path.startswith(settings.LOGIN_URL):
                return True

    return False


class SiteLoginRequiredMiddleware:
    """Redirect unauthenticated visitors to LOGIN_URL when private deployment mode is enabled."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if is_site_login_required():
            user = getattr(request, 'user', None)
            if not (user and user.is_authenticated) and not _is_exempt_path(request.path):
                return redirect_to_login(
                    request.get_full_path(),
                    login_url=settings.LOGIN_URL,
                )
        return self.get_response(request)
