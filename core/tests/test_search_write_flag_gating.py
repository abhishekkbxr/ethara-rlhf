import pytest
from django.urls import reverse
import importlib

from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db

search_views_module = importlib.import_module("core.views.search")


def _search_post_payload():
    return {
        "platform": "youtube",
        "keyword": "gaming",
        "region": ["US"],
        "region[]": ["US"],
        "days_before": ["90"],
        "days_before[]": ["90"],
        "max_results": "1",
        "language": "en",
    }


def test_search_results_always_passes_active_company(client, settings, monkeypatch):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = False

    user = UserFactory()
    active_company = CompanyFactory(slug="search-active")
    CompanyMembershipFactory(user=user, company=active_company)
    client.force_login(user)

    seen = {}

    class DummyYouTubeService:
        def __init__(self, user=None, language=None, company=None):
            seen["init_company"] = company

        def search_channels(self, **kwargs):
            seen["search_company"] = kwargs.get("company")
            return {"channels": [], "totalResults": 0, "published_after": "2025-01-01T00:00:00Z"}

    monkeypatch.setattr(search_views_module, "YouTubeService", DummyYouTubeService)

    response = client.post(reverse("core:search_results"), data=_search_post_payload())

    assert response.status_code == 302
    assert seen["init_company"] == active_company
    assert seen["search_company"] == active_company


def test_search_results_passes_company_when_write_flag_enabled(client, settings, monkeypatch):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    active_company = CompanyFactory(slug="search-active-write")
    CompanyMembershipFactory(user=user, company=active_company)
    client.force_login(user)

    seen = {}

    class DummyYouTubeService:
        def __init__(self, user=None, language=None, company=None):
            seen["init_company"] = company

        def search_channels(self, **kwargs):
            seen["search_company"] = kwargs.get("company")
            return {"channels": [], "totalResults": 0, "published_after": "2025-01-01T00:00:00Z"}

    monkeypatch.setattr(search_views_module, "YouTubeService", DummyYouTubeService)

    response = client.post(reverse("core:search_results"), data=_search_post_payload())

    assert response.status_code == 302
    assert seen["init_company"] == active_company
    assert seen["search_company"] == active_company
