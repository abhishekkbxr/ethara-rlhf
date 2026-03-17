import pytest
from django.urls import reverse

from core.models import SearchResult
from core.services.channel_list_service import (
    CHANNEL_MAX_PAGE_NUMBER,
    build_channels_querystring,
    build_channels_page,
    get_cached_default_channels_page,
    normalize_channel_page_number,
)
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_cached_default_channels_page_returns_page_ids_and_has_next():
    company = CompanyFactory(slug="channels-page-company")

    for index in range(26):
        SearchResult.objects.create(
            keyword=f"k{index}",
            channel_id=f"UC_PAGE_{index}",
            channel_name=f"Channel {index}",
            company=company,
        )

    page_data = get_cached_default_channels_page(company, page_number=1)

    assert len(page_data["page_ids"]) == 25
    assert page_data["has_next"] is True


def test_build_channels_page_avoids_exact_count(monkeypatch):
    company = CompanyFactory(slug="channels-fast-page")
    SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_FAST_1",
        channel_name="Fast Channel",
        company=company,
    )

    def _explode(*args, **kwargs):
        raise AssertionError("Exact count should not run during fast page build")

    monkeypatch.setattr("django.db.models.query.QuerySet.count", _explode)

    page_obj = build_channels_page(
        SearchResult.objects.filter(company=company),
        page_number=1,
        active_company=company,
        use_cached_default=False,
    )

    assert [channel.channel_id for channel in page_obj.object_list] == ["UC_FAST_1"]


def test_normalize_channel_page_number_caps_large_values():
    assert normalize_channel_page_number("1000000000") == CHANNEL_MAX_PAGE_NUMBER
    assert normalize_channel_page_number("-5") == 1


def test_build_channels_page_caps_large_requested_page(monkeypatch):
    company = CompanyFactory(slug="channels-page-cap")
    captured = {}

    def fake_slice(queryset, *, page_number=1, per_page=25):
        captured["page_number"] = page_number
        return {"page_ids": [], "has_next": False}

    monkeypatch.setattr(
        "core.services.channel_list_service.get_channel_page_slice",
        fake_slice,
    )
    monkeypatch.setattr(
        "core.services.channel_list_service.fetch_optimized_channels_by_ids",
        lambda channel_ids: [],
    )

    page_obj = build_channels_page(
        SearchResult.objects.filter(company=company),
        page_number=10**9,
        active_company=company,
        use_cached_default=False,
    )

    assert captured["page_number"] == CHANNEL_MAX_PAGE_NUMBER
    assert page_obj.number == CHANNEL_MAX_PAGE_NUMBER
    assert page_obj.object_list == []


def test_build_channels_querystring_excludes_page_and_preserves_filters():
    from django.http import QueryDict

    filters = QueryDict("page=3&country=IN&relevant_category=gaming&relevant_category=education")

    querystring = build_channels_querystring(filters, exclude={"page"})

    assert querystring == "country=IN&relevant_category=gaming&relevant_category=education"


def test_channels_list_enqueues_exact_total_count_warm_when_missing(client, monkeypatch):
    user = UserFactory()
    company = CompanyFactory(slug="channels-count-warm")
    CompanyMembershipFactory(user=user, company=company)

    SearchResult.objects.create(
        keyword="k1",
        channel_id="UC_COUNT_WARM_1",
        channel_name="Warm Count Channel",
        company=company,
    )

    session = client.session
    session["active_company_id"] = company.id
    session.save()
    client.force_login(user)

    enqueued = {}

    monkeypatch.setattr("core.views.channels.cache.add", lambda *args, **kwargs: True)

    class DummyTask:
        @staticmethod
        def delay(**kwargs):
            enqueued.update(kwargs)

    monkeypatch.setattr("core.tasks.warm_channel_total_count_for_company", DummyTask())
    monkeypatch.setattr(
        "core.services.channel_list_service.get_warmed_channel_total_count",
        lambda active_company: None,
    )
    monkeypatch.setattr(
        "core.services.channel_list_service.get_approximate_queryset_count",
        lambda queryset: 1,
    )

    response = client.get(reverse("core:channels_list"))

    assert response.status_code == 200
    assert enqueued == {"company_id": company.id}
    assert "Showing 1 to 1" in response.content.decode("utf-8")
    assert " of " not in response.content.decode("utf-8")


def test_channels_list_next_link_does_not_duplicate_page_param(client):
    user = UserFactory()
    company = CompanyFactory(slug="channels-pagination-links")
    CompanyMembershipFactory(user=user, company=company)

    for index in range(26):
        SearchResult.objects.create(
            keyword=f"k{index}",
            channel_id=f"UC_LINK_{index}",
            channel_name=f"Link Channel {index}",
            company=company,
        )

    session = client.session
    session["active_company_id"] = company.id
    session.save()
    client.force_login(user)

    response = client.get(reverse("core:channels_list"), {"page": 1, "sort_by": "views"})

    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert '?page=2&sort_by=views' in html
    assert '?page=2&page=1' not in html


def test_channels_list_shows_exact_total_only_when_cached(client, monkeypatch):
    user = UserFactory()
    company = CompanyFactory(slug="channels-exact-total")
    CompanyMembershipFactory(user=user, company=company)

    for index in range(3):
        SearchResult.objects.create(
            keyword=f"k{index}",
            channel_id=f"UC_TOTAL_{index}",
            channel_name=f"Exact Total {index}",
            company=company,
        )

    session = client.session
    session["active_company_id"] = company.id
    session.save()
    client.force_login(user)

    monkeypatch.setattr(
        "core.services.channel_list_service.get_warmed_channel_total_count",
        lambda active_company: 3,
    )

    response = client.get(reverse("core:channels_list"))

    assert response.status_code == 200
    assert "Showing 1 to 3 of 3 channels" in response.content.decode("utf-8")
