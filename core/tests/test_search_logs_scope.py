import pytest
from django.urls import reverse

from core.models import ActivityLog, SearchLog, SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_search_logs_are_scoped_to_active_company(client):
    user = UserFactory(username="active-user")
    active_company = CompanyFactory(slug="logs-scope-active")
    other_company = CompanyFactory(slug="logs-scope-other")
    other_user = UserFactory(username="other-user")

    CompanyMembershipFactory(user=user, company=active_company)
    CompanyMembershipFactory(user=other_user, company=other_company)

    active_batch = "actlog0001"
    other_batch = "actlog0002"

    ActivityLog.objects.create(
        batch_id=active_batch,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Active company search",
    )
    SearchLog.objects.create(
        batch_id=active_batch,
        log_message="Active company log",
    )
    SearchResult.objects.create(
        company=active_company,
        batch_id=active_batch,
        keyword="gaming",
        channel_id="UC_ACTIVE_LOG",
        channel_name="Active Log Channel",
    )

    ActivityLog.objects.create(
        batch_id=other_batch,
        user=other_user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Other company search",
    )
    SearchLog.objects.create(
        batch_id=other_batch,
        log_message="Other company log",
    )
    SearchResult.objects.create(
        company=other_company,
        batch_id=other_batch,
        keyword="finance",
        channel_id="UC_OTHER_LOG",
        channel_name="Other Log Channel",
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:activity_logs"))

    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert "Active company log" in html
    assert "Other company log" not in html
    assert 'value="%s"' % other_user.id not in html


def test_search_logs_without_active_company_show_only_current_user_batches(client):
    user = UserFactory(username="solo-user")
    other_user = UserFactory(username="other-solo")

    own_batch = "sololog001"
    other_batch = "sololog002"

    ActivityLog.objects.create(
        batch_id=own_batch,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Own search",
    )
    SearchLog.objects.create(
        batch_id=own_batch,
        log_message="Own visible log",
    )

    ActivityLog.objects.create(
        batch_id=other_batch,
        user=other_user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Other search",
    )
    SearchLog.objects.create(
        batch_id=other_batch,
        log_message="Other hidden log",
    )

    client.force_login(user)

    response = client.get(reverse("core:activity_logs"))

    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert "Own visible log" in html
    assert "Other hidden log" not in html


def test_search_logs_page_avoids_exact_count(monkeypatch, client):
    user = UserFactory(username="fast-logs-user")
    batch_id = "fastlogs001"

    ActivityLog.objects.create(
        batch_id=batch_id,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Fast logs search",
    )
    SearchLog.objects.create(
        batch_id=batch_id,
        log_message="Fast logs entry",
    )

    def _explode(*args, **kwargs):
        raise AssertionError("Exact count should not run during logs page build")

    monkeypatch.setattr("django.db.models.query.QuerySet.count", _explode)

    client.force_login(user)
    response = client.get(reverse("core:activity_logs"))

    assert response.status_code == 200
    assert "Fast logs entry" in response.content.decode("utf-8")


def test_search_logs_batch_filter_matches_prefix(client):
    user = UserFactory(username="prefix-user")
    matching_batch = "prefixlog001"
    other_batch = "otherlog001"

    ActivityLog.objects.create(
        batch_id=matching_batch,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Matching search",
    )
    SearchLog.objects.create(
        batch_id=matching_batch,
        log_message="Matching prefix log",
    )

    ActivityLog.objects.create(
        batch_id=other_batch,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Other search",
    )
    SearchLog.objects.create(
        batch_id=other_batch,
        log_message="Other prefix log",
    )

    client.force_login(user)
    response = client.get(reverse("core:activity_logs"), {"batch_id": "prefix"})

    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert "Matching prefix log" in html
    assert "Other prefix log" not in html
