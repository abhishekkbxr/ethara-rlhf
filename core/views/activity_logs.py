from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render

from core.models import ActivityLog, SearchLog
from core.services.activity_page_service import (
    build_activity_page,
    get_activity_filter_users,
    get_activity_queryset,
    get_scoped_activity_queryset,
    normalize_activity_page_number,
)

@login_required
def activity_page(request):
    """Activity page showing all user activities with filtering."""
    filters = {
        'user_id': request.GET.get('user_id'),
        'batch_id': request.GET.get('batch_id')
    }

    page_number = normalize_activity_page_number(request.GET.get("page"))
    queryset = get_activity_queryset(request, filters)
    page_obj = build_activity_page(queryset, page_number)

    context = {
        'page_obj': page_obj,
        'users': get_activity_filter_users(request),
        'current_filters': filters,
    }
    return render(request, 'activity.html', context)

@login_required
def activity_logs(request):
    """List all activity logs."""
    logs = ActivityLog.objects.all().order_by('-timestamp')

    # Paginate results
    paginator = Paginator(logs, 25)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'logs.html', {'page_obj': page_obj})

@login_required
def activity_log_detail(request, batch_id):
    """Display detailed information about an activity log."""
    activity = get_object_or_404(get_scoped_activity_queryset(request), batch_id=batch_id)
    search_logs = SearchLog.objects.filter(batch_id=batch_id).order_by('timestamp')

    context = {
        'activity': activity,
        'search_logs': search_logs
    }

    return render(request, 'log_detail.html', context)


@login_required
def activity_details_json(request, batch_id):
    activity = get_object_or_404(
        get_scoped_activity_queryset(request),
        batch_id=batch_id,
    )

    return JsonResponse(
        {
            "batch_id": str(activity.batch_id),
            "title": activity.title,
            "activity_type": activity.activity_type,
            "status": activity.status,
            "details": activity.details,
            "error_message": activity.error_message,
            "result": activity.result,
            "timestamp": activity.timestamp.isoformat(),
            "user": activity.user.username if activity.user else "System",
        }
    )
