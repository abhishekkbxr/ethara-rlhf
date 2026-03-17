from datetime import datetime, timedelta, time

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import Keyword, SearchResult
from core.tests.factories import CampaignFactory, CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_channels_list_scopes_filter_metadata_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="channels-filter-active")
    other_company = CompanyFactory(slug="channels-filter-other")
    CompanyMembershipFactory(user=user, company=active_company)

    CampaignFactory(company=active_company, owner=user, name="Active Campaign")
    CampaignFactory(company=other_company, name="Other Campaign")

    Keyword.objects.create(
        phrase="active phrase",
        language="en",
        owner=user,
        company=active_company,
        use_case="Lead Gen",
    )
    Keyword.objects.create(
        phrase="other phrase",
        language="en",
        owner=UserFactory(),
        company=other_company,
        use_case="Other Use Case",
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:channels_list"))

    assert response.status_code == 200
    assert [campaign["name"] for campaign in response.context["all_campaigns"]] == ["Active Campaign"]
    assert response.context["use_cases"] == ["Lead Gen"]


def test_channels_use_case_filter_does_not_use_other_company_keywords(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="channels-usecase-active")
    other_company = CompanyFactory(slug="channels-usecase-other")
    CompanyMembershipFactory(user=user, company=active_company)

    SearchResult.objects.create(
        keyword="shared phrase",
        channel_id="UC_SHARED",
        channel_name="Shared Channel",
        company=active_company,
    )
    Keyword.objects.create(
        phrase="shared phrase",
        language="en",
        owner=UserFactory(),
        company=other_company,
        use_case="Other Use Case",
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:channels_list"), {"use_case": "Other Use Case"})

    assert response.status_code == 200
    assert list(response.context["page_obj"].object_list) == []


def test_channels_updated_at_filter_today_preserves_day_boundaries(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="channels-updated-at-active")
    CompanyMembershipFactory(user=user, company=active_company)

    today = timezone.localdate()
    current_tz = timezone.get_current_timezone()

    in_range_start = timezone.make_aware(datetime.combine(today, time.min), current_tz)
    in_range_end = timezone.make_aware(datetime.combine(today, time(23, 59, 59)), current_tz)
    out_of_range = in_range_start - timedelta(seconds=1)

    SearchResult.objects.create(
        keyword="creator",
        channel_id="UC_UPDATED_AT_START",
        channel_name="Today Start",
        company=active_company,
        data_refreshed_at=in_range_start,
    )
    SearchResult.objects.create(
        keyword="creator",
        channel_id="UC_UPDATED_AT_END",
        channel_name="Today End",
        company=active_company,
        data_refreshed_at=in_range_end,
    )
    SearchResult.objects.create(
        keyword="creator",
        channel_id="UC_UPDATED_AT_OLD",
        channel_name="Yesterday",
        company=active_company,
        data_refreshed_at=out_of_range,
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:channels_list"), {"updated_at_filter": "today"})

    assert response.status_code == 200
    assert {channel.channel_id for channel in response.context["page_obj"].object_list} == {
        "UC_UPDATED_AT_START",
        "UC_UPDATED_AT_END",
    }
