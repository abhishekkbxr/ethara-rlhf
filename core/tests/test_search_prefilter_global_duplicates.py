from types import SimpleNamespace

import pytest
from django.utils import timezone

from core.models import SearchResult, YouTubeApiKey
from core.services.tiktok_service import TikTokService
from core.services.youtube_service import YouTubeService
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db


def _create_active_key(company):
    return YouTubeApiKey.objects.create(
        key="AIzaSyCompanyScopedSearchKey123456789",
        company=company,
        added_by="ops@example.com",
        language="en",
        is_active=True,
        is_available=True,
        is_valid=True,
        last_validated=timezone.now(),
    )


def test_youtube_search_processes_cross_company_channels(monkeypatch):
    owner_company = CompanyFactory(slug="owner-co")
    search_company = CompanyFactory(slug="search-co")
    _create_active_key(search_company)

    SearchResult.objects.create(
        keyword="existing",
        region="US",
        published_after="2025-01-01T00:00:00Z",
        channel_id="UC_DUPLICATE",
        channel_name="Already Present",
        company=owner_company,
    )

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=search_company)
    monkeypatch.setattr(
        service,
        "_api_call_with_retry",
        lambda api_call, operation_name: {
            "items": [
                {
                    "id": {"videoId": "video-1"},
                    "snippet": {
                        "channelId": "UC_DUPLICATE",
                        "channelTitle": "Already Present",
                        "title": "Video",
                        "description": "Desc",
                        "publishedAt": "2025-01-01T00:00:00Z",
                    },
                }
            ]
        },
    )
    monkeypatch.setattr(
        service,
        "get_channel_details",
        lambda *args, **kwargs: {
            "channel_id": "UC_DUPLICATE",
            "channel_name": "Created for Search Company",
            "channel_country": "US",
            "channel_language": "en",
            "subscriber_count": 1000,
            "videos_count_last_month": 5,
            "avg_views_last_month": 100,
            "max_views": 200,
            "median_views": 150,
            "p90_views": 180,
            "p30_views": 120,
            "median_comments": 10,
            "comments_views_ratio": 0.1,
            "is_eligible": False,
            "platform": "youtube",
        },
    )

    response = service.search_channels(
        keyword="gaming",
        region="US",
        max_results=1,
        days_before=90,
        language="en",
        company=search_company,
    )

    assert response["totalResults"] == 1
    assert response["channels"][0]["channel_id"] == "UC_DUPLICATE"
    assert SearchResult.objects.filter(channel_id="UC_DUPLICATE").count() == 2


def test_tiktok_search_processes_cross_company_channels(monkeypatch):
    owner_company = CompanyFactory(slug="owner-tiktok")
    search_company = CompanyFactory(slug="search-tiktok")

    SearchResult.objects.create(
        keyword="existing",
        region="US",
        published_after="2025-01-01T00:00:00Z",
        channel_id="dup_user",
        channel_name="Dup User",
        company=owner_company,
        platform="tiktok",
    )

    monkeypatch.setattr(TikTokService, "_create_client", lambda self: object())
    service = TikTokService(language="en")
    monkeypatch.setattr(
        service,
        "_extract_tiktok_user_data",
        lambda *args, **kwargs: [{"username": "dup_user", "videos": []}],
    )
    monkeypatch.setattr(
        service,
        "get_channel_details",
        lambda *args, **kwargs: {
            "channel_id": "dup_user",
            "channel_name": "Created TikTok User",
            "channel_description": "",
            "channel_country": "US",
            "channel_language": "en",
            "subscriber_count": 1200,
            "videos_count_last_month": 4,
            "avg_views_last_month": 100,
            "max_views": 200,
            "median_views": 150,
            "p90_views": 180,
            "p30_views": 120,
            "median_comments": 12,
            "comments_views_ratio": 0.1,
            "video_id": None,
            "video_title": None,
            "is_eligible": False,
            "platform": "tiktok",
        },
    )

    response = service.search_channels(
        keyword="fitness",
        region="US",
        max_results=1,
        days_before=90,
        language="en",
        company=search_company,
    )

    assert response["totalResults"] == 1
    assert response["channels"][0]["channel_id"] == "dup_user"
    assert SearchResult.objects.filter(channel_id="dup_user").count() == 2


def test_youtube_search_skips_channels_below_min_subscribers(monkeypatch):
    search_company = CompanyFactory(slug="search-co-min-subs")
    _create_active_key(search_company)

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=search_company)
    monkeypatch.setattr(
        service,
        "_api_call_with_retry",
        lambda api_call, operation_name: {
            "items": [
                {
                    "id": {"videoId": "video-1"},
                    "snippet": {
                        "channelId": "UC_TOO_SMALL",
                        "channelTitle": "Too Small",
                        "title": "Video",
                        "description": "Desc",
                        "publishedAt": "2025-01-01T00:00:00Z",
                    },
                }
            ]
        },
    )
    monkeypatch.setattr(
        service,
        "get_channel_details",
        lambda *args, **kwargs: {
            "channel_id": "UC_TOO_SMALL",
            "channel_name": "Too Small",
            "channel_country": "US",
            "channel_language": "en",
            "subscriber_count": 999,
            "videos_count_last_month": 5,
            "avg_views_last_month": 100,
            "max_views": 200,
            "median_views": 150,
            "p90_views": 180,
            "p30_views": 120,
            "median_comments": 10,
            "comments_views_ratio": 0.1,
            "is_eligible": False,
            "platform": "youtube",
        },
    )

    response = service.search_channels(
        keyword="gaming",
        region="US",
        max_results=1,
        days_before=90,
        language="en",
        company=search_company,
    )

    assert response["totalResults"] == 0
    assert response["channels"] == []
    assert SearchResult.objects.filter(channel_id="UC_TOO_SMALL").count() == 0


def test_tiktok_search_skips_channels_below_min_subscribers(monkeypatch):
    search_company = CompanyFactory(slug="search-tiktok-min-subs")

    monkeypatch.setattr(TikTokService, "_create_client", lambda self: object())
    service = TikTokService(language="en")
    monkeypatch.setattr(
        service,
        "_extract_tiktok_user_data",
        lambda *args, **kwargs: [{"username": "tiny_user", "videos": []}],
    )
    monkeypatch.setattr(
        service,
        "get_channel_details",
        lambda *args, **kwargs: {
            "channel_id": "tiny_user",
            "channel_name": "Tiny User",
            "channel_description": "",
            "channel_country": "US",
            "channel_language": "en",
            "subscriber_count": 999,
            "videos_count_last_month": 4,
            "avg_views_last_month": 100,
            "max_views": 200,
            "median_views": 150,
            "p90_views": 180,
            "p30_views": 120,
            "median_comments": 12,
            "comments_views_ratio": 0.1,
            "video_id": None,
            "video_title": None,
            "is_eligible": False,
            "platform": "tiktok",
        },
    )

    response = service.search_channels(
        keyword="fitness",
        region="US",
        max_results=1,
        days_before=90,
        language="en",
        company=search_company,
    )

    assert response["totalResults"] == 0
    assert response["channels"] == []
    assert SearchResult.objects.filter(channel_id="tiny_user").count() == 0
