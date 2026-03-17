from __future__ import annotations

from datetime import datetime, time, timedelta
from types import SimpleNamespace

from django.core.cache import cache
from django.db.models import Avg, Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.company_context import get_or_create_clipwise_company
from core.company_scope import scoped_queryset
from core.models import Company, SearchResult
from core.services.cache_utils import cached_queryset_result, company_cache_key


LANGUAGE_NAMES = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    "ru": "Russian",
    "ar": "Arabic",
    "hi": "Hindi",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "tr": "Turkish",
    "pl": "Polish",
    "vi": "Vietnamese",
    "th": "Thai",
    "id": "Indonesian",
}

LANGUAGE_MAPPING = [
    ("en", "English"),
    ("es", "Spanish"),
    ("pt", "Portuguese"),
    ("fr", "French"),
    ("null", "Not Specified"),
]

TARGET_LANGUAGE_CODES = [code for code, _ in LANGUAGE_MAPPING]
VISIBLE_TARGET_LANGUAGES = ["English", "Spanish", "Portuguese", "French"]

DASHBOARD_WINDOW_DAYS = 30
SUMMARY_CACHE_TIMEOUT = 60 * 60
LANGUAGE_METRICS_CACHE_TIMEOUT = 60 * 60
TIME_REPORT_CACHE_TIMEOUT = 30 * 60
DASHBOARD_ACTIVE_TTL = 5 * 60
DASHBOARD_CACHE_PRESENCE_TTL = max(
    SUMMARY_CACHE_TIMEOUT,
    LANGUAGE_METRICS_CACHE_TIMEOUT,
    TIME_REPORT_CACHE_TIMEOUT,
)


def _scoped_search_results(active_company):
    if active_company is None:
        return SearchResult.objects.none()
    return scoped_queryset(
        SearchResult.objects.all(),
        SimpleNamespace(active_company=active_company),
    )


def _window_start_date(today=None):
    today = today or timezone.localdate()
    return today - timedelta(days=DASHBOARD_WINDOW_DAYS - 1)


def _day_start(value):
    return timezone.make_aware(datetime.combine(value, time.min))


def _windowed_search_results(active_company, today=None):
    today = today or timezone.localdate()
    return _scoped_search_results(active_company).filter(
        search_date__gte=_day_start(_window_start_date(today)),
    )


def _normalize_language_key(value):
    return value if value is not None else "null"


def _date_ranges(today):
    last_5_days = [today - timedelta(days=i) for i in range(5)]

    current_week_start = today
    while current_week_start.weekday() != 0:
        current_week_start -= timedelta(days=1)

    last_2_weeks = [
        current_week_start,
        current_week_start - timedelta(weeks=1),
    ]
    return last_5_days, last_2_weeks


def get_dashboard_context(active_company):
    summary = get_summary_metrics(active_company)
    language_metrics = get_language_metrics(active_company)
    time_report = get_time_report(active_company)
    mark_dashboard_cache_present(active_company)

    return {
        "total_channels": summary["total_channels"],
        "eligible_channels": summary["eligible_channels"],
        "avg_metrics": summary["avg_metrics"],
        "language_metrics": language_metrics,
        "outdated_channels": summary["outdated_channels"],
        "daily_counts": time_report["daily_counts"],
        "weekly_counts": time_report["weekly_counts"],
        "mtd_counts": time_report["mtd_counts"],
        "total_counts": time_report["total_counts"],
        "target_languages": VISIBLE_TARGET_LANGUAGES,
        "language_mapping": LANGUAGE_MAPPING,
        "LANGUAGE_NAMES": LANGUAGE_NAMES,
        "dashboard_window_days": DASHBOARD_WINDOW_DAYS,
    }


def get_dashboard_companies():
    companies = list(Company.objects.filter(is_active=True).order_by("id"))
    clipwise = get_or_create_clipwise_company()
    if all(company.id != clipwise.id for company in companies):
        companies.append(clipwise)
    return companies


def warm_dashboard_cache(active_company):
    return get_dashboard_context(active_company)


def dashboard_active_key(active_company):
    return f"dashboard-active:{company_cache_key(active_company)}"


def dashboard_cache_presence_key(active_company):
    return f"dashboard-cache-present:{company_cache_key(active_company)}"


def mark_dashboard_company_active(active_company):
    if active_company is None:
        return
    cache.set(
        dashboard_active_key(active_company),
        True,
        DASHBOARD_ACTIVE_TTL,
    )


def is_dashboard_company_active(active_company):
    if active_company is None:
        return False
    return bool(cache.get(dashboard_active_key(active_company)))


def mark_dashboard_cache_present(active_company):
    if active_company is None:
        return
    cache.set(
        dashboard_cache_presence_key(active_company),
        True,
        DASHBOARD_CACHE_PRESENCE_TTL,
    )


def has_dashboard_cache(active_company):
    if active_company is None:
        return False
    return bool(cache.get(dashboard_cache_presence_key(active_company)))


def invalidate_dashboard_cache_presence(active_company):
    if active_company is None:
        return
    cache.delete(dashboard_cache_presence_key(active_company))


def get_summary_metrics(active_company):
    today = timezone.localdate()
    queryset = _windowed_search_results(active_company, today=today)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        queryset,
        extra=("dashboard-summary", cache_key, today.isoformat()),
        timeout=SUMMARY_CACHE_TIMEOUT,
    )
    def _compute():
        one_day_ago = timezone.now() - timedelta(days=1)
        metrics = queryset.aggregate(
            total_channels=Count("id"),
            eligible_channels=Count("id", filter=Q(is_eligible=True)),
            outdated_channels=Count("id", filter=Q(updated_at__lt=one_day_ago)),
            avg_subscribers=Avg("subscriber_count"),
            avg_views=Avg("median_views"),
            avg_cv_ratio=Avg("comments_views_ratio"),
        )
        return {
            "total_channels": metrics["total_channels"],
            "eligible_channels": metrics["eligible_channels"],
            "outdated_channels": metrics["outdated_channels"],
            "avg_metrics": {
                "avg_subscribers": int(metrics["avg_subscribers"] or 0),
                "avg_views": int(metrics["avg_views"] or 0),
                "avg_cv_ratio": float(metrics["avg_cv_ratio"] or 0),
            },
        }

    return _compute()


def get_language_metrics(active_company):
    today = timezone.localdate()
    queryset = _windowed_search_results(active_company, today=today)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        queryset,
        extra=("dashboard-language-metrics", cache_key, today.isoformat()),
        timeout=LANGUAGE_METRICS_CACHE_TIMEOUT,
    )
    def _compute():
        rows = list(
            queryset.exclude(channel_language__isnull=True)
            .values("channel_language")
            .annotate(
                total_channels=Count("id"),
                relevant_channels=Count("id", filter=Q(is_relevant=True)),
                relevant_with_email=Count(
                    "id",
                    filter=Q(is_relevant=True, channel_email__isnull=False),
                ),
                views_above_10k=Count(
                    "id",
                    filter=Q(is_relevant=True, median_views__gte=10000),
                ),
                views_5k_10k=Count(
                    "id",
                    filter=Q(
                        is_relevant=True,
                        median_views__gte=5000,
                        median_views__lt=10000,
                    ),
                ),
                views_2k_5k=Count(
                    "id",
                    filter=Q(
                        is_relevant=True,
                        median_views__gte=2000,
                        median_views__lt=5000,
                    ),
                ),
                views_below_2k=Count(
                    "id",
                    filter=Q(is_relevant=True, median_views__lt=2000),
                ),
            )
            .order_by("-total_channels")
        )

        for row in rows:
            row["language"] = LANGUAGE_NAMES.get(
                row["channel_language"],
                row["channel_language"],
            )
        return rows

    return _compute()


def get_time_report(active_company):
    today = timezone.localdate()
    queryset = _windowed_search_results(active_company, today=today)
    cache_key = company_cache_key(active_company)

    @cached_queryset_result(
        queryset,
        extra=("dashboard-time-report", cache_key, today.isoformat()),
        timeout=TIME_REPORT_CACHE_TIMEOUT,
    )
    def _compute():
        last_5_days, last_2_weeks = _date_ranges(today)
        oldest_week_start = last_2_weeks[-1]
        week_end = last_2_weeks[0] + timedelta(days=7)
        language_codes = [code for code in TARGET_LANGUAGE_CODES if code != "null"]

        relevant_queryset = queryset.filter(is_relevant=True).filter(
            Q(channel_language__in=language_codes) | Q(channel_language__isnull=True)
        )

        week_start_dt = _day_start(oldest_week_start)
        week_end_dt = _day_start(week_end)
        daily_rows = list(
            relevant_queryset.filter(
                search_date__gte=week_start_dt,
                search_date__lt=week_end_dt,
            )
            .annotate(search_day=TruncDate("search_date"))
            .values("channel_language", "search_day")
            .annotate(total=Count("id"))
        )

        daily_counts_map = {
            (_normalize_language_key(row["channel_language"]), row["search_day"]): row["total"]
            for row in daily_rows
        }

        daily_counts = {}
        for lang in TARGET_LANGUAGE_CODES:
            daily_counts[lang] = [
                {
                    "date": day.strftime("%d/%m"),
                    "count": daily_counts_map.get((lang, day), 0),
                }
                for day in last_5_days
            ]

        weekly_counts = {}
        for lang in TARGET_LANGUAGE_CODES:
            weekly_counts[lang] = [
                {
                    "date": week_start.strftime("%d/%m"),
                    "count": sum(
                        daily_counts_map.get(
                            (lang, week_start + timedelta(days=day_offset)),
                            0,
                        )
                        for day_offset in range(7)
                    ),
                }
                for week_start in last_2_weeks
            ]

        rolling_counts = {lang: 0 for lang in TARGET_LANGUAGE_CODES}
        for row in relevant_queryset.values(
            "channel_language"
        ).annotate(total=Count("id")):
            lang_key = _normalize_language_key(row["channel_language"])
            if lang_key in rolling_counts:
                rolling_counts[lang_key] = row["total"]

        return {
            "daily_counts": daily_counts,
            "weekly_counts": weekly_counts,
            "mtd_counts": rolling_counts,
            "total_counts": rolling_counts.copy(),
        }

    return _compute()
