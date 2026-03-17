from cacheops import cached_as
from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import ImproperlyConfigured


def cached_queryset_result(*samples, extra, timeout):
    def decorator(func):
        if not getattr(settings, "CACHEOPS_ENABLED", True):
            return func
        try:
            return cached_as(*samples, extra=extra, timeout=timeout)(func)
        except ImproperlyConfigured:
            return func

    return decorator


def company_cache_key(active_company):
    if active_company is None:
        return "no-company"
    return f"{active_company.slug}:{active_company.pk}"


def get_shared_cache():
    try:
        return caches["shared"]
    except Exception:
        return caches["default"]
