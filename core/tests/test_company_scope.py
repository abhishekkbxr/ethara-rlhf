from types import SimpleNamespace

import pytest

from core.company_scope import assign_company_for_write, scoped_queryset
from core.models import Campaign
from core.tests.factories import CampaignFactory, CompanyFactory, UserFactory


pytestmark = pytest.mark.django_db


def _request_with_company(company):
    return SimpleNamespace(active_company=company)


def test_scoped_queryset_always_scopes_to_active_company():
    clipwise = CompanyFactory(slug="clipwise")
    other = CompanyFactory(slug="other-co")
    campaign_clipwise = CampaignFactory(company=clipwise)
    campaign_legacy = CampaignFactory(company=None)
    CampaignFactory(company=other)

    scoped_ids = set(scoped_queryset(Campaign.objects.all(), _request_with_company(clipwise)).values_list("id", flat=True))

    assert scoped_ids == {campaign_clipwise.id, campaign_legacy.id}


def test_scoped_queryset_for_clipwise_includes_legacy_null_rows():
    clipwise = CompanyFactory(slug="clipwise")
    other = CompanyFactory(slug="other-co")
    campaign_clipwise = CampaignFactory(company=clipwise)
    campaign_legacy = CampaignFactory(company=None)
    CampaignFactory(company=other)

    scoped_ids = set(scoped_queryset(Campaign.objects.all(), _request_with_company(clipwise)).values_list("id", flat=True))

    assert campaign_clipwise.id in scoped_ids
    assert campaign_legacy.id in scoped_ids
    assert len(scoped_ids) == 2


def test_scoped_queryset_for_external_company_excludes_legacy_rows():
    clipwise = CompanyFactory(slug="clipwise")
    external = CompanyFactory(slug="agency-one")
    campaign_external = CampaignFactory(company=external)
    CampaignFactory(company=clipwise)
    CampaignFactory(company=None)

    scoped_ids = set(scoped_queryset(Campaign.objects.all(), _request_with_company(external)).values_list("id", flat=True))

    assert scoped_ids == {campaign_external.id}


def test_assign_company_for_write_sets_company_when_enabled():
    company = CompanyFactory(slug="agency-write")
    campaign = CampaignFactory.build(company=None, owner=UserFactory())

    assign_company_for_write(campaign, _request_with_company(company))

    assert campaign.company_id == company.id


def test_assign_company_for_write_does_not_override_existing_company():
    existing_company = CompanyFactory(slug="existing-co")
    other_company = CompanyFactory(slug="other-co")
    campaign = CampaignFactory.build(company=existing_company, owner=UserFactory())

    assign_company_for_write(campaign, _request_with_company(other_company))

    assert campaign.company_id == existing_company.id
