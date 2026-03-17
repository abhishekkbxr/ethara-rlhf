from __future__ import annotations

import json
from math import ceil
from types import SimpleNamespace

from django.core.paginator import Paginator
from django.contrib.auth.models import User
from django.db.models import Case, IntegerField, OuterRef, Prefetch, Subquery, Value, When

from constants.constants import YOUTUBE_CHANNEL_CATEGORIES
from core.company_scope import scoped_queryset
from core.models import ActivityLog, Campaign, CampaignChannel, Keyword, SearchResult, Tag
from core.services.cache_utils import cached_queryset_result, company_cache_key, get_shared_cache


FILTER_METADATA_CACHE_TIMEOUT = 30 * 60
CHANNEL_DEFAULT_PAGE_CACHE_TIMEOUT = 60 * 60
CHANNEL_DEFAULT_PAGE_SIZE = 25
CHANNEL_MAX_PAGE_NUMBER = 1000
CHANNEL_TOTAL_COUNT_WARM_DEBOUNCE_SECONDS = 5 * 60
DEFAULT_CHANNEL_SORT_BY = "updated_at"
DEFAULT_CHANNEL_SORT_ORDER = "desc"
CHANNEL_TOTAL_COUNT_CACHE_PREFIX = "channels-total-count"
shared_cache = get_shared_cache()

VALID_CHANNEL_SORT_FIELDS = {
    "updated_at": "updated_at",
    "views": "median_views",
    "subscribers": "subscriber_count",
    "videos": "videos_count_last_month",
    "cv": "comments_views_ratio",
}


class FastChannelsPage:
    def __init__(
        self,
        *,
        object_list,
        number,
        per_page,
        has_next,
        total_count=None,
        total_count_is_approx=False,
        total_count_cache_missing=False,
    ):
        self.object_list = object_list
        self.number = number
        self.per_page = per_page
        self._has_next = has_next
        self.total_count = total_count
        self.total_count_is_approx = total_count_is_approx
        self.total_count_cache_missing = total_count_cache_missing
        self.paginator = FastChannelsPaginator(self)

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


class FastChannelsPaginator:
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

    def get_elided_page_range(self, number, on_each_side=2, on_ends=1):
        if self.page.total_count is None:
            pages = []
            if self.page.has_previous():
                pages.append(number - 1)
            pages.append(number)
            if self.page.has_next():
                pages.append(number + 1)
            return pages

        paginator = Paginator(range(self.page.total_count), self.page.per_page)
        return paginator.get_elided_page_range(
            number=number,
            on_each_side=on_each_side,
            on_ends=on_ends,
        )


def _scoped_search_results(active_company):
    if active_company is None:
        return SearchResult.objects.none()
    return scoped_queryset(
        SearchResult.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def _scoped_campaigns(active_company):
    if active_company is None:
        return Campaign.objects.none()
    return scoped_queryset(
        Campaign.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def _scoped_keywords(active_company):
    if active_company is None:
        return Keyword.objects.none()
    return scoped_queryset(
        Keyword.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def get_tag_group_map():
    tags_queryset = Tag.objects.all()

    @cached_queryset_result(
        tags_queryset,
        extra=("channel-tag-groups",),
        timeout=FILTER_METADATA_CACHE_TIMEOUT,
    )
    def _compute():
        grouped_tags = {}
        for group, tags in tags_queryset.values_list("group", "tags"):
            if isinstance(tags, list):
                grouped_tags.setdefault(group or "Ungrouped", set()).update(tags)
        return {
            group: sorted(values)
            for group, values in grouped_tags.items()
        }

    return _compute()


def get_channels_filter_metadata(active_company):
    campaigns_queryset = _scoped_campaigns(active_company)
    keywords_queryset = _scoped_keywords(active_company)
    tags_queryset = Tag.objects.all()
    users_queryset = User.objects.filter(is_active=True)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        campaigns_queryset,
        keywords_queryset,
        tags_queryset,
        users_queryset,
        extra=("channels-filters", cache_key),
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

        all_campaigns = list(
            campaigns_queryset.order_by("name").values("id", "name", "owner_id")
        )

        users = list(
            users_queryset.order_by("username").values("id", "username")
        )

        grouped_tags = {}
        all_tags = set()
        for group, tags in tags_queryset.values_list("group", "tags"):
            if isinstance(tags, list):
                group_name = group or "Ungrouped"
                grouped_tags.setdefault(group_name, set()).update(tags)
                all_tags.update(tags)

        return {
            "users": users,
            "all_campaigns": all_campaigns,
            "categories": sorted(YOUTUBE_CHANNEL_CATEGORIES),
            "use_cases": use_cases,
            "tag_groups": sorted(
                [group for group in grouped_tags.keys() if group and group != "Ungrouped"]
            ),
            "all_tags": sorted(all_tags),
        }

    return _compute()


def get_channel_ordering(sort_by=DEFAULT_CHANNEL_SORT_BY, sort_order=DEFAULT_CHANNEL_SORT_ORDER):
    sort_field = VALID_CHANNEL_SORT_FIELDS.get(sort_by, VALID_CHANNEL_SORT_FIELDS[DEFAULT_CHANNEL_SORT_BY])
    if sort_order == "asc":
        return [sort_field, "id"]
    return [f"-{sort_field}", "-id"]


def normalize_channel_page_number(page_number):
    try:
        page_number = int(page_number or 1)
    except (TypeError, ValueError):
        return 1
    return max(1, min(page_number, CHANNEL_MAX_PAGE_NUMBER))


def build_channels_querystring(filters, *, exclude=None):
    exclude = set(exclude or [])
    if hasattr(filters, "copy"):
        querydict = filters.copy()
        for key in exclude:
            if key in querydict:
                del querydict[key]
        return querydict.urlencode()

    pairs = []
    for key, value in filters.items():
        if key in exclude or value in (None, ""):
            continue
        pairs.append((key, value))

    from urllib.parse import urlencode

    return urlencode(pairs, doseq=True)


def is_default_channels_listing(filters):
    if hasattr(filters, "lists"):
        keys = {
            key
            for key, values in filters.lists()
            if key not in {"page", "sort_by", "sort_order"} and any(value for value in values)
        }
        return not keys

    return not {
        key
        for key, value in filters.items()
        if key not in {"page", "sort_by", "sort_order"} and value
    }


def get_cached_default_channels_page(
    active_company,
    *,
    page_number=1,
    per_page=CHANNEL_DEFAULT_PAGE_SIZE,
    sort_by=DEFAULT_CHANNEL_SORT_BY,
    sort_order=DEFAULT_CHANNEL_SORT_ORDER,
):
    page_number = normalize_channel_page_number(page_number)
    queryset = _scoped_search_results(active_company)
    cache_key = company_cache_key(active_company)
    ordering = get_channel_ordering(sort_by=sort_by, sort_order=sort_order)

    @cached_queryset_result(
        queryset,
        extra=(
            "channels-default-page",
            cache_key,
            sort_by,
            sort_order,
            page_number,
            per_page,
        ),
        timeout=CHANNEL_DEFAULT_PAGE_CACHE_TIMEOUT,
    )
    def _compute():
        start = max(page_number - 1, 0) * per_page
        stop = start + per_page + 1
        ordered_queryset = queryset.order_by(*ordering)
        page_ids = list(
            ordered_queryset.values_list("id", flat=True)[start:stop]
        )
        return {
            "page_ids": page_ids[:per_page],
            "has_next": len(page_ids) > per_page,
        }

    return _compute()


def get_channel_page_slice(queryset, *, page_number=1, per_page=CHANNEL_DEFAULT_PAGE_SIZE):
    page_number = normalize_channel_page_number(page_number)
    start = max(page_number - 1, 0) * per_page
    stop = start + per_page + 1
    page_ids = list(queryset.values_list("id", flat=True)[start:stop])
    return {
        "page_ids": page_ids[:per_page],
        "has_next": len(page_ids) > per_page,
    }


def get_approximate_queryset_count(queryset):
    try:
        explain_output = queryset.order_by().values("id").explain(format="json")
        explain_data = json.loads(explain_output)
        plan = explain_data[0].get("Plan", {}) if explain_data else {}
        estimated_rows = int(plan.get("Plan Rows") or 0)
        return max(estimated_rows, 0)
    except Exception:
        return None


def get_cached_channel_total_count(active_company):
    queryset = _scoped_search_results(active_company)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        queryset,
        extra=("channels-total-count", cache_key),
        timeout=CHANNEL_DEFAULT_PAGE_CACHE_TIMEOUT,
    )
    def _compute():
        return queryset.count()

    total_count = _compute()
    shared_cache.set(
        f"{CHANNEL_TOTAL_COUNT_CACHE_PREFIX}:{cache_key}",
        total_count,
        CHANNEL_DEFAULT_PAGE_CACHE_TIMEOUT,
    )
    return total_count


def get_warmed_channel_total_count(active_company):
    return shared_cache.get(
        f"{CHANNEL_TOTAL_COUNT_CACHE_PREFIX}:{company_cache_key(active_company)}"
    )


def get_channel_total_count_cache_key(active_company):
    return f"{CHANNEL_TOTAL_COUNT_CACHE_PREFIX}:{company_cache_key(active_company)}"


def get_channel_total_count_warm_debounce_key(active_company):
    if active_company is None:
        return None
    return f"channels-total-count-warm:{active_company.id}"


def invalidate_channel_total_count_cache(active_company):
    if active_company is None:
        return
    shared_cache.delete(get_channel_total_count_cache_key(active_company))
    warm_key = get_channel_total_count_warm_debounce_key(active_company)
    if warm_key:
        shared_cache.delete(warm_key)


def optimize_channels_queryset(queryset):
    username_subquery = ActivityLog.objects.filter(
        batch_id=OuterRef("batch_id")
    ).values("user__username")[:1]

    campaign_prefetch = Prefetch(
        "campaignchannel_set",
        queryset=CampaignChannel.objects.select_related("campaign").only(
            "id",
            "search_result_id",
            "stage",
            "campaign_id",
            "campaign__id",
            "campaign__name",
        ),
    )

    return queryset.annotate(
        activity_username=Subquery(username_subquery)
    ).prefetch_related(campaign_prefetch).only(
        "id",
        "channel_id",
        "channel_name",
        "channel_custom_url",
        "channel_email",
        "subscriber_count",
        "median_views",
        "videos_count_last_month",
        "comments_views_ratio",
        "batch_id",
        "is_eligible",
        "is_relevant",
        "is_relevant_text",
        "relevant_category",
        "channel_country",
        "channel_language",
        "email_status",
        "data_refreshed_at",
        "updated_at",
        "tags",
        "keyword",
        "platform",
    )


def fetch_optimized_channels_by_ids(channel_ids):
    if not channel_ids:
        return []

    preserved_order = Case(
        *[When(id=channel_id, then=Value(position)) for position, channel_id in enumerate(channel_ids)],
        output_field=IntegerField(),
    )
    queryset = optimize_channels_queryset(
        SearchResult.objects.filter(id__in=channel_ids)
    ).order_by(preserved_order)
    channels = list(queryset)
    hydrate_activity_user_cache(channels)
    return channels


def build_channels_page(
    queryset,
    *,
    page_number=1,
    per_page=CHANNEL_DEFAULT_PAGE_SIZE,
    active_company=None,
    use_cached_default=False,
    sort_by=DEFAULT_CHANNEL_SORT_BY,
    sort_order=DEFAULT_CHANNEL_SORT_ORDER,
):
    page_number = normalize_channel_page_number(page_number)
    total_count_cache_missing = False
    if use_cached_default:
        page_data = get_cached_default_channels_page(
            active_company,
            page_number=page_number,
            per_page=per_page,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        total_count = get_warmed_channel_total_count(active_company)
        if total_count is None:
            total_count_cache_missing = True
            total_count_is_approx = False
        else:
            total_count_is_approx = False
    else:
        ordered_queryset = queryset.order_by(*get_channel_ordering(sort_by=sort_by, sort_order=sort_order))
        page_data = get_channel_page_slice(
            ordered_queryset,
            page_number=page_number,
            per_page=per_page,
        )
        total_count = None
        total_count_is_approx = False

    return FastChannelsPage(
        object_list=fetch_optimized_channels_by_ids(page_data["page_ids"]),
        number=page_number,
        per_page=per_page,
        has_next=page_data["has_next"],
        total_count=total_count,
        total_count_is_approx=total_count_is_approx,
        total_count_cache_missing=total_count_cache_missing,
    )
def hydrate_activity_user_cache(channels):
    for channel in channels:
        username = getattr(channel, "activity_username", None)
        if username:
            channel._activity_user_cache = SimpleNamespace(username=username)
        else:
            channel._activity_user_cache = None
