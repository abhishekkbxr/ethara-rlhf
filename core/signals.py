from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from core.company_context import get_or_create_clipwise_company
from core.models import SearchResult
from core.services.dashboard_metrics import (
    invalidate_dashboard_cache_presence,
    is_dashboard_company_active,
)
from core.services.channel_list_service import invalidate_channel_total_count_cache

WARM_DEBOUNCE_SECONDS = 60


def _schedule_dashboard_warm(instance):
    from core.tasks import warm_dashboard_cache_for_company

    company = instance.company or get_or_create_clipwise_company()
    invalidate_dashboard_cache_presence(company)
    invalidate_channel_total_count_cache(company)

    if not is_dashboard_company_active(company):
        return

    if instance.company_id is not None:
        cache_key = f"dashboard-warm:{instance.company_id}"
        if not cache.add(cache_key, True, WARM_DEBOUNCE_SECONDS):
            return
        transaction.on_commit(
            lambda: warm_dashboard_cache_for_company.delay(company_id=instance.company_id)
        )
        return

    cache_key = "dashboard-warm:clipwise"
    if not cache.add(cache_key, True, WARM_DEBOUNCE_SECONDS):
        return
    transaction.on_commit(
        lambda: warm_dashboard_cache_for_company.delay(company_slug="clipwise")
    )
@receiver(post_save, sender=SearchResult)
def warm_dashboard_after_search_result_save(sender, instance, raw, **kwargs):
    if raw:
        return
    _schedule_dashboard_warm(instance)


@receiver(post_delete, sender=SearchResult)
def warm_dashboard_after_search_result_delete(sender, instance, **kwargs):
    _schedule_dashboard_warm(instance)
