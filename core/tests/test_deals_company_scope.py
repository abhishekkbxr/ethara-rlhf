import pytest
from django.urls import reverse

from core.models import Campaign, CampaignChannel, Deal, SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_deal_create_scopes_campaign_channel_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="deals-create-active")
    other_company = CompanyFactory(slug="deals-create-other")
    CompanyMembershipFactory(user=user, company=active_company)
    CompanyMembershipFactory(user=user, company=other_company)

    own_channel = SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_DEAL_ACTIVE",
        channel_name="Active Deal Channel",
        company=active_company,
    )
    other_channel = SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_DEAL_OTHER",
        channel_name="Other Deal Channel",
        company=other_company,
    )

    own_campaign = Campaign.objects.create(name="Own Campaign", owner=user, company=active_company)
    other_campaign = Campaign.objects.create(name="Other Campaign", owner=user, company=other_company)
    own_campaign_channel = CampaignChannel.objects.create(campaign=own_campaign, search_result=own_channel)
    other_campaign_channel = CampaignChannel.objects.create(campaign=other_campaign, search_result=other_channel)

    client.force_login(user)
    _set_active_company(client, active_company)

    own_response = client.post(
        reverse("core:deal_create", kwargs={"campaign_channel_id": own_campaign_channel.id}),
        data={
            "deal-deal_type": "fixed",
            "deal-guaranteed_amount": "1000",
            "deal-status": "accepted",
            "deal-deal_stage": "Lead",
        },
    )
    other_response = client.post(
        reverse("core:deal_create", kwargs={"campaign_channel_id": other_campaign_channel.id}),
        data={
            "deal-deal_type": "fixed",
            "deal-guaranteed_amount": "1000",
            "deal-status": "accepted",
            "deal-deal_stage": "Lead",
        },
    )

    assert own_response.status_code == 302
    assert other_response.status_code == 404


def test_deal_edit_and_delete_scope_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="deals-edit-active")
    other_company = CompanyFactory(slug="deals-edit-other")
    CompanyMembershipFactory(user=user, company=active_company)
    CompanyMembershipFactory(user=user, company=other_company)

    own_channel = SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_DEAL_EDIT_ACTIVE",
        channel_name="Active Edit Channel",
        company=active_company,
    )
    other_channel = SearchResult.objects.create(
        keyword="k2",
        channel_id="UC_DEAL_EDIT_OTHER",
        channel_name="Other Edit Channel",
        company=other_company,
    )

    own_campaign = Campaign.objects.create(name="Own Edit Campaign", owner=user, company=active_company)
    other_campaign = Campaign.objects.create(name="Other Edit Campaign", owner=user, company=other_company)

    own_deal = Deal.objects.create(deal_type="fixed", guaranteed_amount=1000)
    other_deal = Deal.objects.create(deal_type="fixed", guaranteed_amount=2000)
    CampaignChannel.objects.create(campaign=own_campaign, search_result=own_channel, deal=own_deal)
    CampaignChannel.objects.create(campaign=other_campaign, search_result=other_channel, deal=other_deal)

    client.force_login(user)
    _set_active_company(client, active_company)

    own_edit = client.post(
        reverse("core:deal_edit", kwargs={"deal_id": own_deal.id}),
        data={
            "deal-deal_type": "fixed",
            "deal-guaranteed_amount": "1500",
            "deal-status": "accepted",
            "deal-deal_stage": "Lead",
        },
    )
    other_edit = client.post(
        reverse("core:deal_edit", kwargs={"deal_id": other_deal.id}),
        data={
            "deal-deal_type": "fixed",
            "deal-guaranteed_amount": "2500",
            "deal-status": "accepted",
            "deal-deal_stage": "Lead",
        },
    )
    own_delete = client.post(reverse("core:deal_delete", kwargs={"deal_id": own_deal.id}))
    other_delete = client.post(reverse("core:deal_delete", kwargs={"deal_id": other_deal.id}))

    assert own_edit.status_code == 302
    assert own_delete.status_code == 302
    assert other_edit.status_code == 404
    assert other_delete.status_code == 404
