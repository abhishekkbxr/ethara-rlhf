from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render

from core.services.dashboard_metrics import (
    get_dashboard_context,
    has_dashboard_cache,
    mark_dashboard_company_active,
)
from core.tasks import warm_dashboard_cache_for_company


DASHBOARD_WARM_DEBOUNCE_SECONDS = 60

@login_required
def dashboard(request):
    """Dashboard view with cached tenant-aware statistics and metrics."""
    context = get_dashboard_context(getattr(request, "active_company", None))
    return render(request, "dashboard.html", context)


@login_required
def dashboard_presence_ping(request):
    active_company = getattr(request, "active_company", None)
    mark_dashboard_company_active(active_company)

    if (
        active_company
        and not has_dashboard_cache(active_company)
        and cache.add(
            f"dashboard-presence-warm:{active_company.id}",
            True,
            DASHBOARD_WARM_DEBOUNCE_SECONDS,
        )
    ):
        warm_dashboard_cache_for_company.delay(company_id=active_company.id)

    return JsonResponse({"ok": True})
