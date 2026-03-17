from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def _create_search_result(company, channel_id, **overrides):
    updated_at = overrides.pop("updated_at", None)
    search_date = overrides.pop("search_date", None)
    defaults = {
        "keyword": "creator",
        "channel_id": channel_id,
        "channel_name": f"Channel {channel_id}",
        "company": company,
        "channel_language": "en",
        "is_eligible": True,
        "is_relevant": True,
        "subscriber_count": 1000,
        "median_views": 2000,
        "comments_views_ratio": 1.5,
    }
    defaults.update(overrides)
    result = SearchResult.objects.create(**defaults)

    updates = {}
    if updated_at is not None:
        updates["updated_at"] = updated_at
    if search_date is not None:
        updates["search_date"] = search_date
    if updates:
        SearchResult.objects.filter(pk=result.pk).update(**updates)
        result.refresh_from_db()
    return result


def test_dashboard_scopes_metrics_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="dashboard-active")
    other_company = CompanyFactory(slug="dashboard-other")
    CompanyMembershipFactory(user=user, company=active_company)

    _create_search_result(
        active_company,
        "UC_ACTIVE",
        channel_language="en",
        subscriber_count=1200,
        median_views=3200,
        comments_views_ratio=2.5,
        channel_email="active@example.com",
        updated_at=timezone.now() - timedelta(hours=2),
    )
    _create_search_result(
        other_company,
        "UC_OTHER",
        channel_language="es",
        subscriber_count=999999,
        median_views=999999,
        comments_views_ratio=99,
        updated_at=timezone.now() - timedelta(days=2),
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:dashboard"))

    assert response.status_code == 200
    assert response.context["total_channels"] == 1
    assert response.context["eligible_channels"] == 1
    assert response.context["outdated_channels"] == 0
    assert response.context["avg_metrics"]["avg_subscribers"] == 1200
    assert response.context["avg_metrics"]["avg_views"] == 3200
    assert response.context["total_counts"]["en"] == 1
    assert response.context["total_counts"]["es"] == 0
    assert sum(day["count"] for day in response.context["daily_counts"]["en"]) == 1


def test_dashboard_for_clipwise_includes_legacy_rows(client):
    user = UserFactory()
    clipwise = CompanyFactory(slug="clipwise")
    other_company = CompanyFactory(slug="dashboard-other")
    CompanyMembershipFactory(user=user, company=clipwise)

    _create_search_result(clipwise, "UC_CLIPWISE", channel_language="en")
    _create_search_result(None, "UC_LEGACY", channel_language="en")
    _create_search_result(other_company, "UC_OTHER", channel_language="en")

    client.force_login(user)
    _set_active_company(client, clipwise)

    response = client.get(reverse("core:dashboard"))

    assert response.status_code == 200
    assert response.context["total_channels"] == 2
    assert response.context["total_counts"]["en"] == 2
    assert response.context["eligible_channels"] == 2


def test_dashboard_excludes_rows_older_than_30_days(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="dashboard-windowed")
    CompanyMembershipFactory(user=user, company=active_company)

    _create_search_result(
        active_company,
        "UC_RECENT",
        channel_language="en",
        subscriber_count=1500,
        median_views=2500,
        search_date=timezone.now() - timedelta(days=5),
    )
    _create_search_result(
        active_company,
        "UC_OLD",
        channel_language="es",
        subscriber_count=900000,
        median_views=900000,
        updated_at=timezone.now() - timedelta(days=40),
        search_date=timezone.now() - timedelta(days=31),
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:dashboard"))

    assert response.status_code == 200
    assert response.context["dashboard_window_days"] == 30
    assert response.context["total_channels"] == 1
    assert response.context["total_counts"]["en"] == 1
    assert response.context["total_counts"]["es"] == 0
    assert response.context["mtd_counts"]["en"] == 1
    assert response.context["mtd_counts"]["es"] == 0
