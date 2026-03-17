import importlib

import pytest
from django.urls import reverse

from core.models import SearchResult
from core.services.dashboard_metrics import (
    has_dashboard_cache,
    mark_dashboard_cache_present,
    mark_dashboard_company_active,
)
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db(transaction=True)
dashboard_views = importlib.import_module("core.views.dashboard")


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_search_result_save_skips_dashboard_warm_for_inactive_company(monkeypatch):
    company = CompanyFactory(slug="warm-company-inactive")
    captured = {"called": False}

    monkeypatch.setattr("core.signals.transaction.on_commit", lambda fn: fn())
    monkeypatch.setattr("core.signals.cache.add", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        "core.tasks.warm_dashboard_cache_for_company.delay",
        lambda **kwargs: captured.__setitem__("called", True),
    )

    SearchResult.objects.create(
        company=company,
        keyword="creator",
        channel_id="UC_WARM_1",
        channel_name="Warm Company Channel",
    )

    assert captured["called"] is False


def test_search_result_save_enqueues_dashboard_warm_for_active_company(monkeypatch):
    company = CompanyFactory(slug="warm-company-active")
    captured = {}

    monkeypatch.setattr("core.signals.transaction.on_commit", lambda fn: fn())
    monkeypatch.setattr("core.signals.cache.add", lambda *args, **kwargs: True)
    mark_dashboard_company_active(company)

    def fake_delay(*, company_id=None, company_slug=None):
        captured["company_id"] = company_id
        captured["company_slug"] = company_slug

    monkeypatch.setattr("core.tasks.warm_dashboard_cache_for_company.delay", fake_delay)

    SearchResult.objects.create(
        company=company,
        keyword="creator",
        channel_id="UC_WARM_2",
        channel_name="Warm Company Channel",
    )

    assert captured == {"company_id": company.id, "company_slug": None}


def test_dashboard_presence_ping_marks_active_and_enqueues_when_cache_missing(client, monkeypatch):
    user = UserFactory()
    company = CompanyFactory(slug="dashboard-ping-active")
    CompanyMembershipFactory(user=user, company=company)
    captured = {}

    def fake_delay(*, company_id=None, company_slug=None):
        captured["company_id"] = company_id
        captured["company_slug"] = company_slug

    monkeypatch.setattr(dashboard_views.warm_dashboard_cache_for_company, "delay", fake_delay)

    client.force_login(user)
    _set_active_company(client, company)

    response = client.get(reverse("core:dashboard_presence_ping"))

    assert response.status_code == 200
    assert captured == {"company_id": company.id, "company_slug": None}


def test_dashboard_presence_ping_skips_enqueue_when_cache_exists(client, monkeypatch):
    user = UserFactory()
    company = CompanyFactory(slug="dashboard-ping-cached")
    CompanyMembershipFactory(user=user, company=company)
    captured = {"called": False}

    monkeypatch.setattr(
        dashboard_views.warm_dashboard_cache_for_company,
        "delay",
        lambda **kwargs: captured.__setitem__("called", True),
    )

    client.force_login(user)
    _set_active_company(client, company)
    mark_dashboard_cache_present(company)

    response = client.get(reverse("core:dashboard_presence_ping"))

    assert response.status_code == 200
    assert captured["called"] is False
    assert has_dashboard_cache(company) is True
