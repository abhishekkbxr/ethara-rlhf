import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.tests.factories import CampaignFactory


pytestmark = pytest.mark.django_db


def test_check_company_backfill_reports_counts(capsys):
    CampaignFactory(company=None)
    CampaignFactory()

    call_command("check_company_backfill", "--models", "campaign")

    output = capsys.readouterr().out
    assert "Campaign" in output
    assert "null_company=1" in output


def test_check_company_backfill_fails_when_nulls_and_fail_flag_set():
    CampaignFactory(company=None)

    with pytest.raises(CommandError):
        call_command("check_company_backfill", "--models", "campaign", "--fail-on-null")
