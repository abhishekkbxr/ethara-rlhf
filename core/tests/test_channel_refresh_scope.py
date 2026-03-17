import pytest
from django.urls import reverse

from core.models import SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_refresh_channel_denies_cross_company_access(client, settings):
    settings.MULTI_COMPANY_READ = True

    user = UserFactory()
    requester_company = CompanyFactory(slug="requester-co")
    other_company = CompanyFactory(slug="other-co")
    CompanyMembershipFactory(user=user, company=requester_company)
    channel = SearchResult.objects.create(
        keyword="gaming",
        channel_id="UC_SCOPE_BLOCK_001",
        channel_name="Other Company Channel",
        company=other_company,
    )

    client.force_login(user)
    response = client.get(reverse("core:refresh_channel", args=[channel.id]))

    assert response.status_code == 404


def test_refresh_channel_uses_request_active_company_for_api_keys(client, settings, monkeypatch):
    settings.MULTI_COMPANY_READ = True

    user = UserFactory()
    clipwise = CompanyFactory(slug="clipwise")
    CompanyMembershipFactory(user=user, company=clipwise)
    channel = SearchResult.objects.create(
        keyword="legacy",
        channel_id="UC_SCOPE_CLIPWISE_001",
        channel_name="Legacy Clipwise Channel",
        company=None,
    )

    seen = {}

    class FakeYouTubeService:
        def __init__(self, user=None, language=None, company=None):
            seen["company"] = company

        def get_channel_details(self, channel_id):
            return {}

    monkeypatch.setattr("core.views.channels.YouTubeService", FakeYouTubeService)

    client.force_login(user)
    response = client.get(reverse("core:refresh_channel", args=[channel.id]))

    assert response.status_code == 302
    assert seen["company"] is not None
    assert seen["company"].slug == "clipwise"
