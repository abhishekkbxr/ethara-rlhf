import pytest

from core.services.xai_service import XAIService


pytestmark = pytest.mark.django_db


def test_xai_service_evaluate_channel_relevance_parses_json(monkeypatch):
    service = XAIService()
    monkeypatch.setattr(
        service.xai_client,
        "complete",
        lambda **kwargs: '{"eligible": true, "usecase_type": "Gaming", "reason": null, "language": "en"}',
    )

    result = service.evaluate_channel_relevance(
        channel_data={"channel_id": "UC1", "channel_name": "Test Channel", "channel_description": "desc"},
        recent_videos=["video 1", "video 2"],
    )

    assert result["is_relevant"] is True
    assert result["relevant_category"] == "Gaming"
    assert result["not_relevant_reason"] is None
    assert result["channel_language"] == "en"


def test_xai_service_evaluate_channel_relevance_parses_fenced_json(monkeypatch):
    service = XAIService()
    monkeypatch.setattr(
        service.xai_client,
        "complete",
        lambda **kwargs: '```json\n{"eligible": false, "reason": "Not niche", "language": "es"}\n```',
    )

    result = service.evaluate_channel_relevance(
        channel_data={"channel_id": "UC2", "channel_name": "Test Channel 2", "channel_description": "desc"},
        recent_videos=["video 1"],
    )

    assert result["is_relevant"] is False
    assert result["not_relevant_reason"] == "Not niche"
    assert result["channel_language"] == "es"


def test_xai_service_evaluate_channel_relevance_handles_invalid_json(monkeypatch):
    service = XAIService()
    monkeypatch.setattr(service.xai_client, "complete", lambda **kwargs: "not-json")

    result = service.evaluate_channel_relevance(
        channel_data={"channel_id": "UC3", "channel_name": "Test Channel 3", "channel_description": "desc"},
        recent_videos=[],
    )

    assert result["is_relevant"] is False
    assert result["not_relevant_reason"] == "Invalid JSON response"
