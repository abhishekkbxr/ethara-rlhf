from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Q

from core.company_scope import scoped_queryset
from core.models import SearchLog, ActivityLog, SearchResult, CompanyMembership
import logging

logger = logging.getLogger(__name__)
LOG_PAGE_SIZE = 50
LOG_MAX_PAGE_NUMBER = 1000


class FastLogsPage:
    def __init__(self, *, object_list, number, per_page, has_next):
        self.object_list = object_list
        self.number = number
        self.per_page = per_page
        self._has_next = has_next
        self.paginator = FastLogsPaginator(self)

    def __iter__(self):
        return iter(self.object_list)

    def __len__(self):
        return len(self.object_list)

    def has_previous(self):
        return self.number > 1

    def has_next(self):
        return self._has_next

    def has_other_pages(self):
        return self.has_previous() or self.has_next()

    def previous_page_number(self):
        return max(1, self.number - 1)

    def next_page_number(self):
        return self.number + 1

    def start_index(self):
        if not self.object_list:
            return 0
        return (self.number - 1) * self.per_page + 1

    def end_index(self):
        if not self.object_list:
            return 0
        return self.start_index() + len(self.object_list) - 1


class FastLogsPaginator:
    def __init__(self, page):
        self.page = page

    @property
    def count(self):
        return self.page.end_index()

    @property
    def num_pages(self):
        return max(self.page.number + (1 if self.page.has_next() else 0), 1)


def normalize_logs_page_number(page_number):
    try:
        page_number = int(page_number or 1)
    except (TypeError, ValueError):
        return 1
    return max(1, min(page_number, LOG_MAX_PAGE_NUMBER))


def build_logs_page(queryset, page_number):
    page_number = normalize_logs_page_number(page_number)
    start = (page_number - 1) * LOG_PAGE_SIZE
    stop = start + LOG_PAGE_SIZE + 1
    rows = list(queryset[start:stop])
    page_rows = rows[:LOG_PAGE_SIZE]
    return FastLogsPage(
        object_list=page_rows,
        number=page_number,
        per_page=LOG_PAGE_SIZE,
        has_next=len(rows) > LOG_PAGE_SIZE,
    )


def _has_active_membership(user, company):
    if not user or company is None:
        return False
    return CompanyMembership.objects.filter(
        user=user,
        company=company,
        is_active=True,
        company__is_active=True,
    ).exists()


def _use_personal_log_scope(request):
    active_company = getattr(request, "active_company", None)
    return active_company is None or not _has_active_membership(request.user, active_company)


def _scoped_log_users(request):
    active_company = getattr(request, "active_company", None)
    if _use_personal_log_scope(request):
        return User.objects.filter(id=request.user.id, is_active=True).order_by("username")

    return User.objects.filter(
        is_active=True,
        company_memberships__company=active_company,
        company_memberships__is_active=True,
    ).distinct().order_by("username")


def _scoped_search_logs_queryset(request):
    base_queryset = SearchLog.objects.only("batch_id", "channel_id", "log_message", "timestamp")
    active_company = getattr(request, "active_company", None)
    if _use_personal_log_scope(request):
        user_batch_ids = ActivityLog.objects.filter(user=request.user).values_list("batch_id", flat=True).distinct()
        return base_queryset.filter(batch_id__in=user_batch_ids)

    company_result_batch_ids = scoped_queryset(
        SearchResult.objects.exclude(batch_id__isnull=True).exclude(batch_id__exact=""),
        request,
    ).values_list("batch_id", flat=True).distinct()
    company_member_batch_ids = ActivityLog.objects.filter(
        user__company_memberships__company=active_company,
        user__company_memberships__is_active=True,
    ).values_list("batch_id", flat=True).distinct()

    return base_queryset.filter(
        Q(batch_id__in=company_result_batch_ids) | Q(batch_id__in=company_member_batch_ids)
    ).distinct()

@login_required
def view_search_logs(request):
    """Displays SearchLog entries with filtering."""
    users = _scoped_log_users(request)
    
    # Get filter parameters
    user_id_filter = request.GET.get('user_id')
    batch_id_filter = request.GET.get('batch_id')
    
    current_filters = {
        'user_id': user_id_filter,
        'batch_id': batch_id_filter
    }

    # Base queryset
    queryset = _scoped_search_logs_queryset(request).order_by('-timestamp')

    try:
        # Apply filters
        if user_id_filter:
            # Find batch_ids associated with the selected user
            user_batch_ids = ActivityLog.objects.filter(user_id=user_id_filter).values_list('batch_id', flat=True).distinct()
            queryset = queryset.filter(batch_id__in=user_batch_ids)
            # Convert user_id_filter back to int for template comparison if needed
            try:
                current_filters['user_id'] = int(user_id_filter)
            except (ValueError, TypeError):
                 current_filters['user_id'] = None # Handle case where user_id is not a valid int

        if batch_id_filter:
            queryset = queryset.filter(batch_id__istartswith=batch_id_filter.strip())

        page_number = normalize_logs_page_number(request.GET.get('page'))
        page_obj = build_logs_page(queryset, page_number)

        # Fetch related ActivityLog details (User, Activity Type) for the logs on the current page
        batch_ids_on_page = [log.batch_id for log in page_obj]
        activity_logs_on_page = ActivityLog.objects.filter(batch_id__in=batch_ids_on_page).select_related('user').only(
            'batch_id',
            'activity_type',
            'user__username',
        )
        
        activity_details = {
            str(act.batch_id): {
                'user': act.user, 
                'activity_type': act.get_activity_type_display()
            } 
            for act in activity_logs_on_page
        }

        context = {
            'logs': page_obj, # Renaming to 'logs' to match reference template's pagination usage
            'users': users,
            'current_filters': current_filters,
            'activity_details': activity_details, # Pass the mapping
            'error': None
        }
        
    except Exception as e:
        logger.error(f"Error in view_search_logs: {str(e)}")
        context = {
            'logs': None,
            'users': users,
            'current_filters': current_filters,
            'activity_details': {},
            'error': f"An error occurred while fetching logs: {str(e)}"
        }

    return render(request, 'logs.html', context)
