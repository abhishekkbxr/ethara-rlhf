import pytest

from core.models import SearchResult
from core.services.channel_list_service import (
    get_channel_total_count_warm_debounce_key,
    get_cached_channel_total_count,
    get_cached_default_channels_page,
    invalidate_channel_total_count_cache,
)
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db(transaction=True)


def test_cached_default_channels_page_scopes_rows_to_active_company(monkeypatch):
    active_company = CompanyFactory(slug="cached-channels-active")
    other_company = CompanyFactory(slug="cached-channels-other")

    monkeypatch.setattr("core.signals.transaction.on_commit", lambda fn: fn())
    monkeypatch.setattr("core.signals.cache.add", lambda *args, **kwargs: False)

    active_channel = SearchResult.objects.create(
        company=active_company,
        keyword="creator",
        channel_id="UC_CHANNELS_ACTIVE",
        channel_name="Active Channel",
    )
    SearchResult.objects.create(
        company=other_company,
        keyword="creator",
        channel_id="UC_CHANNELS_OTHER",
        channel_name="Other Channel",
    )

    page_data = get_cached_default_channels_page(active_company)
    total_count = get_cached_channel_total_count(active_company)

    assert page_data["page_ids"] == [active_channel.id]
    assert total_count == 1


def test_invalidate_channel_total_count_cache_clears_warm_debounce_key():
    active_company = CompanyFactory(slug="cached-channels-warm-key")
    warm_key = get_channel_total_count_warm_debounce_key(active_company)

    from core.services.cache_utils import get_shared_cache

    cache = get_shared_cache()
    cache.set(warm_key, True, 60)
    invalidate_channel_total_count_cache(active_company)

    assert cache.get(warm_key) is None
