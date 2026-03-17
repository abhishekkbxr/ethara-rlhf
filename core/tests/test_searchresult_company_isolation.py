import pytest

from core.models import SearchResult
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db


def test_create_from_channel_data_creates_company_specific_copy_for_same_channel():
    company_a = CompanyFactory(slug="company-a")
    company_b = CompanyFactory(slug="company-b")
    existing = SearchResult.objects.create(
        company=company_a,
        keyword="old-keyword",
        channel_id="chan-123",
        channel_name="Original Name",
    )

    created = SearchResult.create_from_channel_data(
        channel_data={"channel_id": "chan-123", "channel_name": "New Name"},
        keyword="new-keyword",
        region="US",
        published_after="2026-01-01T00:00:00Z",
        batch_id="act_test123",
        company=company_b,
    )

    existing.refresh_from_db()
    created.refresh_from_db()
    assert existing.company_id == company_a.id
    assert existing.keyword == "old-keyword"
    assert existing.channel_name == "Original Name"
    assert created.company_id == company_b.id
    assert created.keyword == "new-keyword"
    assert created.channel_name == "New Name"
    assert created.id != existing.id


def test_create_from_channel_data_adopts_legacy_clipwise_rows():
    clipwise = CompanyFactory(slug="clipwise")
    legacy = SearchResult.objects.create(
        company=None,
        keyword="legacy",
        channel_id="chan-legacy",
        channel_name="Legacy Name",
    )

    updated = SearchResult.create_from_channel_data(
        channel_data={"channel_id": "chan-legacy", "channel_name": "Updated Legacy"},
        keyword="clipwise-keyword",
        region="IN",
        published_after="2026-01-01T00:00:00Z",
        batch_id="act_clip123",
        company=clipwise,
    )

    legacy.refresh_from_db()
    assert updated.id == legacy.id
    assert legacy.company_id == clipwise.id
    assert legacy.keyword == "clipwise-keyword"
    assert legacy.channel_name == "Updated Legacy"
