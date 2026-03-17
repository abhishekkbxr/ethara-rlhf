import pytest
from django.db import IntegrityError

from core.models import SearchResult
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db


def test_searchresult_allows_same_channel_for_different_companies():
    company_a = CompanyFactory(slug="unique-a")
    company_b = CompanyFactory(slug="unique-b")
    SearchResult.objects.create(
        company=company_a,
        keyword="k1",
        channel_id="UC_MULTI_COMPANY",
        channel_name="Channel A",
    )
    SearchResult.objects.create(
        company=company_b,
        keyword="k2",
        channel_id="UC_MULTI_COMPANY",
        channel_name="Channel B",
    )

    assert SearchResult.objects.filter(channel_id="UC_MULTI_COMPANY").count() == 2


def test_searchresult_rejects_duplicate_channel_within_same_company():
    company = CompanyFactory(slug="unique-same")
    SearchResult.objects.create(
        company=company,
        keyword="k1",
        channel_id="UC_SAME_COMPANY",
        channel_name="Channel 1",
    )

    with pytest.raises(IntegrityError):
        SearchResult.objects.create(
            company=company,
            keyword="k2",
            channel_id="UC_SAME_COMPANY",
            channel_name="Channel 2",
        )
