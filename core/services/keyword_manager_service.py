from __future__ import annotations

from types import SimpleNamespace

from django.db.models import Q

from core.company_scope import scoped_queryset
from core.forms import SearchForm
from core.models import Keyword, KeywordGroup
from core.services.cache_utils import cached_queryset_result, company_cache_key


FILTER_METADATA_CACHE_TIMEOUT = 10 * 60
KEYWORD_LIST_ONLY_FIELDS = (
    "id",
    "use_case",
    "phrase",
    "status",
    "processing_status",
    "is_processing",
    "error_message",
    "last_error_at",
    "last_run",
    "language",
    "platform",
    "updated_at",
    "group_id",
    "group__name",
)


def _scoped_keywords(active_company):
    if active_company is None:
        return Keyword.objects.none()
    return scoped_queryset(
        Keyword.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def _scoped_keyword_groups(active_company):
    if active_company is None:
        return KeywordGroup.objects.none()
    return scoped_queryset(
        KeywordGroup.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def build_keyword_manager_query(filters):
    query = Q()

    status_filter = filters.get("status", "")
    language_filter = filters.get("language", "")
    last_run_filter = filters.get("last_run", "")
    start_date = filters.get("start_date", "")
    end_date = filters.get("end_date", "")
    uploaded_at_filter = filters.get("uploaded_at", "")
    upload_start_date = filters.get("upload_start_date", "")
    upload_end_date = filters.get("upload_end_date", "")
    processing_status_filter = filters.get("processing_status", "")
    use_case_filter = filters.get("use_case", "")
    keyword_group_filter = filters.get("keyword_group", "")
    platform_filter = filters.get("platform", "")

    from datetime import datetime, timedelta
    from django.utils import timezone

    if status_filter:
        query &= Q(status=status_filter)

    if language_filter:
        query &= Q(language=language_filter)

    if processing_status_filter:
        query &= Q(processing_status=processing_status_filter)

    if use_case_filter:
        query &= Q(use_case=use_case_filter)

    if keyword_group_filter:
        query &= Q(group_id=keyword_group_filter)

    if platform_filter:
        query &= Q(platform__iexact=platform_filter)

    if last_run_filter:
        today = timezone.now().date()
        if last_run_filter == "today":
            query &= Q(last_run__date=today)
        elif last_run_filter == "yesterday":
            query &= Q(last_run__date=today - timedelta(days=1))
        elif last_run_filter == "this_week":
            query &= Q(last_run__date__gte=today - timedelta(days=7))
        elif last_run_filter == "custom" and start_date and end_date:
            try:
                start = datetime.strptime(start_date, "%Y-%m-%d").date()
                end = datetime.strptime(end_date, "%Y-%m-%d").date()
                query &= Q(last_run__date__range=[start, end])
            except ValueError:
                pass

    if uploaded_at_filter:
        today = timezone.now().date()
        if uploaded_at_filter == "today":
            query &= Q(created_at__date=today)
        elif uploaded_at_filter == "yesterday":
            query &= Q(created_at__date=today - timedelta(days=1))
        elif uploaded_at_filter == "this_week":
            query &= Q(created_at__date__gte=today - timedelta(days=7))
        elif uploaded_at_filter == "custom" and upload_start_date and upload_end_date:
            try:
                start = datetime.strptime(upload_start_date, "%Y-%m-%d").date()
                end = datetime.strptime(upload_end_date, "%Y-%m-%d").date()
                query &= Q(created_at__date__range=[start, end])
            except ValueError:
                pass

    return query


def get_keyword_manager_filter_metadata(active_company):
    keywords_queryset = _scoped_keywords(active_company)
    groups_queryset = _scoped_keyword_groups(active_company)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        keywords_queryset,
        groups_queryset,
        extra=("keyword-manager-filters", cache_key),
        timeout=FILTER_METADATA_CACHE_TIMEOUT,
    )
    def _compute():
        use_cases = sorted(
            {
                use_case.strip()
                for use_case in keywords_queryset.exclude(use_case__isnull=True)
                .exclude(use_case__exact="")
                .values_list("use_case", flat=True)
                if use_case and use_case.strip()
            }
        )
        keyword_groups = list(
            groups_queryset.order_by("name").values("id", "name")
        )
        return {
            "use_cases": use_cases,
            "keyword_groups": keyword_groups,
            "languages": SearchForm.LANGUAGE_CHOICES[1:],
        }

    return _compute()


def get_keyword_manager_queryset(request, filters):
    query = build_keyword_manager_query(filters)
    return scoped_queryset(Keyword.objects.all(), request).filter(query).select_related(
        "group"
    ).only(*KEYWORD_LIST_ONLY_FIELDS).order_by("-updated_at")
