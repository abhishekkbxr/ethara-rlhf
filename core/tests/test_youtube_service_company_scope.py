from types import SimpleNamespace
from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import Video, YouTubeApiKey
from core.services.youtube_service import YouTubeService
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db


def _create_active_key(company, key_value, email):
    return YouTubeApiKey.objects.create(
        key=key_value,
        company=company,
        added_by=email,
        language="en",
        is_active=True,
        is_available=True,
        is_valid=True,
        last_validated=timezone.now(),
    )


def test_youtube_service_uses_company_scoped_active_key(monkeypatch):
    company_a = CompanyFactory(slug="co-a")
    company_b = CompanyFactory(slug="co-b")
    _create_active_key(company_a, "AIzaSyCompanyAActiveKey1234567890", "a@co-a.com")
    key_b = _create_active_key(company_b, "AIzaSyCompanyBActiveKey1234567890", "b@co-b.com")

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=company_b)

    assert service.client._developerKey == key_b.key


def test_search_channels_switches_key_context_when_company_changes(monkeypatch):
    company_a = CompanyFactory(slug="co-a")
    company_b = CompanyFactory(slug="co-b")
    key_a = _create_active_key(company_a, "AIzaSyCompanyAKey111111111111111", "a2@co-a.com")
    key_b = _create_active_key(company_b, "AIzaSyCompanyBKey222222222222222", "b2@co-b.com")

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=company_a)
    assert service.client._developerKey == key_a.key

    result = service.search_channels(
        keyword="gaming",
        region="US",
        max_results=0,
        days_before=90,
        language="en",
        company=company_b,
    )

    assert result["channels"] == []
    assert service.company.id == company_b.id
    assert service.client._developerKey == key_b.key


def test_save_video_details_skips_short_videos(monkeypatch):
    company = CompanyFactory(slug="video-store-co")
    _create_active_key(company, "AIzaSyVideoStoreCompanyKey123456789", "video@co.com")

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=company)
    short_video = service._save_video_details(
        {
            "id": "vid-short-1",
            "snippet": {"title": "Short", "publishedAt": "2025-01-01T00:00:00Z"},
            "statistics": {"viewCount": "10", "likeCount": "1", "commentCount": "0"},
            "contentDetails": {"duration": "PT45S"},
        },
        channel_id="UC_VIDEO_FILTER",
        playlist_id="PL_FILTER",
    )
    long_video = service._save_video_details(
        {
            "id": "vid-long-1",
            "snippet": {"title": "Long", "publishedAt": "2025-01-01T00:00:00Z"},
            "statistics": {"viewCount": "10", "likeCount": "1", "commentCount": "0"},
            "contentDetails": {"duration": "PT61S"},
        },
        channel_id="UC_VIDEO_FILTER",
        playlist_id="PL_FILTER",
    )

    assert short_video is None
    assert long_video is not None
    assert Video.objects.filter(video_id="vid-short-1").exists() is False
    assert Video.objects.filter(video_id="vid-long-1").exists() is True


def test_enforce_channel_video_storage_limit_keeps_latest_10_long_videos(monkeypatch):
    company = CompanyFactory(slug="video-trim-co")
    _create_active_key(company, "AIzaSyVideoTrimCompanyKey1234567890", "trim@co.com")

    monkeypatch.setattr(
        "core.services.youtube_service.build",
        lambda *args, **kwargs: SimpleNamespace(_developerKey=kwargs["developerKey"]),
    )

    service = YouTubeService(language="en", company=company)
    channel_id = "UC_TRIM_TEST"

    now = timezone.now()
    for offset in range(12):
        Video.objects.create(
            video_id=f"vid-long-{offset}",
            channel_id=channel_id,
            playlist_id="PL_TRIM",
            platform="youtube",
            title=f"Long {offset}",
            published_at=now - timedelta(minutes=offset),
            duration_seconds=120,
            views=offset + 1,
            likes=0,
            comments=0,
        )

    Video.objects.create(
        video_id="vid-short-delete",
        channel_id=channel_id,
        playlist_id="PL_TRIM",
        platform="youtube",
        title="Short",
        published_at=now,
        duration_seconds=30,
        views=1,
        likes=0,
        comments=0,
    )

    service._enforce_channel_video_storage_limit(channel_id)

    kept_ids = list(
        Video.objects.filter(channel_id=channel_id, platform="youtube")
        .order_by("-published_at")
        .values_list("video_id", flat=True)
    )

    assert len(kept_ids) == 10
    assert "vid-short-delete" not in kept_ids
    assert "vid-long-10" not in kept_ids
    assert "vid-long-11" not in kept_ids
