import pytest
from django.urls import reverse

from core.models import Campaign, CampaignChannel, SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory
from core.views.channels import _get_filtered_channels


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_channels_list_scopes_rows_to_active_company(client, settings):
    settings.MULTI_COMPANY_READ = True

    user = UserFactory()
    active_company = CompanyFactory(slug="channels-scope-active")
    other_company = CompanyFactory(slug="channels-scope-other")
    CompanyMembershipFactory(user=user, company=active_company)

    SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_ACTIVE_ONLY",
        channel_name="Active Company Channel",
        company=active_company,
    )
    SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_OTHER_ONLY",
        channel_name="Other Company Channel",
        company=other_company,
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:channels_list"))

    assert response.status_code == 200
    page_ids = {obj.channel_id for obj in response.context["page_obj"].object_list}
    assert page_ids == {"UC_ACTIVE_ONLY"}


def test_export_channels_scopes_rows_to_active_company(client, settings):
    settings.MULTI_COMPANY_READ = True

    user = UserFactory()
    active_company = CompanyFactory(slug="export-scope-active")
    other_company = CompanyFactory(slug="export-scope-other")
    CompanyMembershipFactory(user=user, company=active_company)

    SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_EXPORT_ACTIVE",
        channel_name="Export Active Channel",
        company=active_company,
    )
    SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_EXPORT_OTHER",
        channel_name="Export Other Channel",
        company=other_company,
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:export_channels"))

    assert response.status_code == 200
    csv_data = response.content.decode("utf-8")
    assert "UC_EXPORT_ACTIVE" in csv_data
    assert "UC_EXPORT_OTHER" not in csv_data


def test_get_filtered_channels_backwards_compatible_without_request_arg():
    queryset = _get_filtered_channels({})
    assert hasattr(queryset, "count")


def test_update_relevance_text_scopes_channel_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="channels-relevance-active")
    other_company = CompanyFactory(slug="channels-relevance-other")
    CompanyMembershipFactory(user=user, company=active_company)

    own_channel = SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_REL_ACTIVE",
        channel_name="Active Channel",
        company=active_company,
    )
    other_channel = SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_REL_OTHER",
        channel_name="Other Channel",
        company=other_company,
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    own_response = client.post(
        reverse("core:update_relevance_text", kwargs={"channel_id": own_channel.id}),
        data='{"relevance_text":"relevant"}',
        content_type="application/json",
    )
    other_response = client.post(
        reverse("core:update_relevance_text", kwargs={"channel_id": other_channel.id}),
        data='{"relevance_text":"relevant"}',
        content_type="application/json",
    )

    assert own_response.status_code == 200
    assert other_response.status_code == 404


def test_campaign_channel_data_json_scopes_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="channels-cc-active")
    other_company = CompanyFactory(slug="channels-cc-other")
    CompanyMembershipFactory(user=user, company=active_company)

    own_channel = SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_CC_ACTIVE",
        channel_name="Active Channel",
        company=active_company,
    )
    other_channel = SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_CC_OTHER",
        channel_name="Other Channel",
        company=other_company,
    )

    own_campaign = Campaign.objects.create(name="Own Campaign", owner=user, company=active_company)
    other_campaign = Campaign.objects.create(name="Other Campaign", owner=UserFactory(), company=other_company)

    own_campaign_channel = CampaignChannel.objects.create(campaign=own_campaign, search_result=own_channel)
    other_campaign_channel = CampaignChannel.objects.create(campaign=other_campaign, search_result=other_channel)

    client.force_login(user)
    _set_active_company(client, active_company)

    own_response = client.get(
        reverse("core:get_campaign_channel_data_json", kwargs={"campaign_channel_id": own_campaign_channel.id})
    )
    other_response = client.get(
        reverse("core:get_campaign_channel_data_json", kwargs={"campaign_channel_id": other_campaign_channel.id})
    )

    assert own_response.status_code == 200
    assert other_response.status_code == 404
