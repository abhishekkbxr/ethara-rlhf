import pytest
from django.core.management import call_command

from core.company_context import CLIPWISE_COMPANY_SLUG
from core.models import Campaign
from core.tests.factories import CampaignFactory


pytestmark = pytest.mark.django_db


def test_backfill_company_fields_updates_campaign_rows():
    campaign_one = CampaignFactory(company=None)
    campaign_two = CampaignFactory(company=None)

    call_command(
        "backfill_company_fields",
        "--company-slug",
        CLIPWISE_COMPANY_SLUG,
        "--models",
        "campaign",
        "--batch-size",
        "1",
    )

    campaign_one.refresh_from_db()
    campaign_two.refresh_from_db()

    assert campaign_one.company is not None
    assert campaign_two.company is not None
    assert campaign_one.company.slug == CLIPWISE_COMPANY_SLUG
    assert campaign_two.company.slug == CLIPWISE_COMPANY_SLUG


def test_backfill_company_fields_dry_run_makes_no_changes():
    campaign = CampaignFactory(company=None)

    call_command(
        "backfill_company_fields",
        "--company-slug",
        CLIPWISE_COMPANY_SLUG,
        "--models",
        "campaign",
        "--dry-run",
    )

    campaign.refresh_from_db()
    assert campaign.company is None
