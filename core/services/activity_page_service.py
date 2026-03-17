from __future__ import annotations

import json
from math import ceil

from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import BooleanField, Case, Q, Value, When

from core.company_scope import scoped_queryset
from core.models import ActivityLog, CompanyMembership, SearchResult
from core.services.cache_utils import cached_queryset_result


ACTIVITY_PAGE_SIZE = 25
ACTIVITY_MAX_PAGE_NUMBER = 1000
ACTIVITY_FILTER_USERS_CACHE_TIMEOUT = 30 * 60


class FastActivityPage:
    def __init__(
        self,
        *,
        object_list,
        number,
        per_page,
        has_next,
        total_count=None,
        total_count_is_approx=False,
    ):
        self.object_list = object_list
        self.number = number
        self.per_page = per_page
        self._has_next = has_next
        self.total_count = total_count
        self.total_count_is_approx = total_count_is_approx
        self.paginator = FastActivityPaginator(self)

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


class FastActivityPaginator:
    ELLIPSIS = Paginator.ELLIPSIS

    def __init__(self, page):
        self.page = page

    @property
    def count(self):
        if self.page.total_count is not None:
            return self.page.total_count
        return self.page.end_index()

    @property
    def num_pages(self):
        if self.page.total_count is None:
            return self.page.number + (1 if self.page.has_next() else 0)
        return max(ceil(self.page.total_count / self.page.per_page), 1)


def normalize_activity_page_number(page_number):
    try:
        page_number = int(page_number or 1)
    except (TypeError, ValueError):
        return 1
    return max(1, min(page_number, ACTIVITY_MAX_PAGE_NUMBER))


def _has_active_membership(user, company):
    if not user or company is None:
        return False
    return CompanyMembership.objects.filter(
        user=user,
        company=company,
        is_active=True,
        company__is_active=True,
    ).exists()


def _use_personal_activity_scope(request):
    active_company = getattr(request, "active_company", None)
    return active_company is None or not _has_active_membership(request.user, active_company)


def get_scoped_activity_queryset(request):
    queryset = ActivityLog.objects.select_related("user").annotate(
        has_details=Case(
            When(~Q(details={}), then=Value(True)),
            When(~Q(error_message__isnull=True) & ~Q(error_message=""), then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        )
    ).only(
        "batch_id",
        "user__username",
        "activity_type",
        "title",
        "status",
        "timestamp",
        "error_message",
    )

    if _use_personal_activity_scope(request):
        return queryset.filter(user=request.user).order_by("-timestamp")

    active_company = getattr(request, "active_company", None)
    company_result_batch_ids = scoped_queryset(
        SearchResult.objects.exclude(batch_id__isnull=True).exclude(batch_id__exact=""),
        request,
    ).values_list("batch_id", flat=True).distinct()
    company_member_activity_filter = Q(
        user__company_memberships__company=active_company,
        user__company_memberships__is_active=True,
    )

    return queryset.filter(
        company_member_activity_filter | Q(batch_id__in=company_result_batch_ids)
    ).distinct().order_by("-timestamp")


def get_activity_filter_users(request):
    if _use_personal_activity_scope(request):
        users_queryset = User.objects.filter(id=request.user.id, is_active=True)
        cache_extra = ("activity-filter-users", "personal", request.user.id)
    else:
        active_company = getattr(request, "active_company", None)
        users_queryset = User.objects.filter(
            is_active=True,
            company_memberships__company=active_company,
            company_memberships__is_active=True,
        ).distinct()
        cache_extra = ("activity-filter-users", "company", active_company.id)

    @cached_queryset_result(
        users_queryset,
        extra=cache_extra,
        timeout=ACTIVITY_FILTER_USERS_CACHE_TIMEOUT,
    )
    def _compute():
        return list(
            users_queryset.order_by("username").values("id", "username")
        )

    return _compute()


def get_approximate_queryset_count(queryset):
    try:
        explain_output = queryset.order_by().values("batch_id").explain(format="json")
        explain_data = json.loads(explain_output)
        plan = explain_data[0].get("Plan", {}) if explain_data else {}
        estimated_rows = int(plan.get("Plan Rows") or 0)
        return max(estimated_rows, 0)
    except Exception:
        return None


def build_activity_page(queryset, page_number):
    page_number = normalize_activity_page_number(page_number)
    start = (page_number - 1) * ACTIVITY_PAGE_SIZE
    stop = start + ACTIVITY_PAGE_SIZE + 1

    rows = list(queryset[start:stop])
    page_rows = rows[:ACTIVITY_PAGE_SIZE]
    has_next = len(rows) > ACTIVITY_PAGE_SIZE

    return FastActivityPage(
        object_list=page_rows,
        number=page_number,
        per_page=ACTIVITY_PAGE_SIZE,
        has_next=has_next,
        total_count=None,
        total_count_is_approx=False,
    )


def get_activity_queryset(request, filters):
    queryset = get_scoped_activity_queryset(request)

    user_id = filters.get("user_id")
    if user_id:
        queryset = queryset.filter(user_id=user_id)

    batch_id = filters.get("batch_id")
    if batch_id:
        queryset = queryset.filter(batch_id__istartswith=batch_id.strip())

    return queryset
