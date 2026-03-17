import pytest
from django.urls import reverse

from core.models import ActivityLog, SearchResult
from core.services.activity_page_service import ACTIVITY_MAX_PAGE_NUMBER, normalize_activity_page_number
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_activity_page_renders_for_authenticated_user(client):
    user = UserFactory()
    ActivityLog.objects.create(
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Test activity",
    )

    client.force_login(user)
    response = client.get(reverse("core:activity_page"))

    assert response.status_code == 200
    assert list(response.context["page_obj"].object_list)[0].title == "Test activity"


def test_activity_page_avoids_exact_count(monkeypatch, client):
    user = UserFactory()
    ActivityLog.objects.create(
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Test activity",
    )

    def _explode(*args, **kwargs):
        raise AssertionError("Exact count should not run during activity page build")

    monkeypatch.setattr("django.db.models.query.QuerySet.count", _explode)

    client.force_login(user)
    response = client.get(reverse("core:activity_page"))

    assert response.status_code == 200


def test_activity_details_json_returns_detail_payload(client):
    user = UserFactory()
    activity = ActivityLog.objects.create(
        user=user,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Refresh creator",
        details={"channel_id": "UC123"},
        status=ActivityLog.STATUS_SUCCESS,
        result={"ok": True},
    )

    client.force_login(user)
    response = client.get(
        reverse("core:activity_details_json", kwargs={"batch_id": activity.batch_id})
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["batch_id"] == activity.batch_id
    assert payload["title"] == "Refresh creator"
    assert payload["details"] == {"channel_id": "UC123"}


def test_normalize_activity_page_number_caps_large_values():
    assert normalize_activity_page_number("1000000000") == ACTIVITY_MAX_PAGE_NUMBER
    assert normalize_activity_page_number("-1") == 1


def test_activity_page_scopes_rows_to_active_company(client):
    user = UserFactory()
    other_user = UserFactory()
    active_company = CompanyFactory(slug="activity-scope-active")
    other_company = CompanyFactory(slug="activity-scope-other")
    CompanyMembershipFactory(user=user, company=active_company)
    CompanyMembershipFactory(user=other_user, company=other_company)

    active_batch = "actpage001"
    other_batch = "actpage002"

    ActivityLog.objects.create(
        batch_id=active_batch,
        user=user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Active activity",
    )
    SearchResult.objects.create(
        company=active_company,
        batch_id=active_batch,
        keyword="gaming",
        channel_id="UC_ACTIVITY_ACTIVE",
        channel_name="Active Activity Channel",
    )

    ActivityLog.objects.create(
        batch_id=other_batch,
        user=other_user,
        activity_type=ActivityLog.TYPE_SEARCH,
        title="Other activity",
    )
    SearchResult.objects.create(
        company=other_company,
        batch_id=other_batch,
        keyword="finance",
        channel_id="UC_ACTIVITY_OTHER",
        channel_name="Other Activity Channel",
    )

    client.force_login(user)
    session = client.session
    session["active_company_id"] = active_company.id
    session.save()

    response = client.get(reverse("core:activity_page"))

    assert response.status_code == 200
    page_titles = [obj.title for obj in response.context["page_obj"].object_list]
    assert page_titles == ["Active activity"]
    assert "Other activity" not in response.content.decode("utf-8")


def test_activity_details_json_is_scoped_to_active_company(client):
    user = UserFactory()
    other_user = UserFactory()
    active_company = CompanyFactory(slug="activity-details-active")
    other_company = CompanyFactory(slug="activity-details-other")
    CompanyMembershipFactory(user=user, company=active_company)
    CompanyMembershipFactory(user=other_user, company=other_company)

    own_batch = "actdetail01"
    other_batch = "actdetail02"

    own_activity = ActivityLog.objects.create(
        batch_id=own_batch,
        user=user,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Own refresh",
    )
    SearchResult.objects.create(
        company=active_company,
        batch_id=own_batch,
        keyword="gaming",
        channel_id="UC_OWN_DETAIL",
        channel_name="Own Detail Channel",
    )

    other_activity = ActivityLog.objects.create(
        batch_id=other_batch,
        user=other_user,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Other refresh",
    )
    SearchResult.objects.create(
        company=other_company,
        batch_id=other_batch,
        keyword="finance",
        channel_id="UC_OTHER_DETAIL",
        channel_name="Other Detail Channel",
    )

    client.force_login(user)
    session = client.session
    session["active_company_id"] = active_company.id
    session.save()

    own_response = client.get(
        reverse("core:activity_details_json", kwargs={"batch_id": own_activity.batch_id})
    )
    other_response = client.get(
        reverse("core:activity_details_json", kwargs={"batch_id": other_activity.batch_id})
    )

    assert own_response.status_code == 200
    assert other_response.status_code == 404
