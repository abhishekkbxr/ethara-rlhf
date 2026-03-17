import pytest
import importlib
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import SearchResult
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db
upload_views_module = importlib.import_module("core.views.upload")


def test_upload_creates_company_copy_for_cross_company_duplicate(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    requester_company = CompanyFactory(slug="upload-requester")
    other_company = CompanyFactory(slug="upload-other")
    CompanyMembershipFactory(user=user, company=requester_company)

    SearchResult.objects.create(
        keyword="existing-keyword",
        channel_id="UC_EXISTS_IN_OTHER",
        channel_name="Existing Channel",
        company=other_company,
    )

    csv_content = (
        "Channel ID,Query\n"
        "UC_EXISTS_IN_OTHER,new-query\n"
        "UC_NEW_FOR_REQUESTER,requester-query\n"
    )
    csv_file = SimpleUploadedFile("channels.csv", csv_content.encode("utf-8"), content_type="text/csv")

    client.force_login(user)
    response = client.post(
        reverse("core:upload"),
        data={"file": csv_file},
    )

    assert response.status_code == 302

    requester_copy = SearchResult.objects.get(channel_id="UC_EXISTS_IN_OTHER", company=requester_company)
    assert requester_copy.keyword == "new-query"
    assert SearchResult.objects.filter(channel_id="UC_EXISTS_IN_OTHER").count() == 2

    second_created = SearchResult.objects.get(channel_id="UC_NEW_FOR_REQUESTER", company=requester_company)
    assert second_created.keyword == "requester-query"


def test_upload_creates_requester_copy_when_legacy_row_exists(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = False

    user = UserFactory()
    requester_company = CompanyFactory(slug="upload-legacy-requester")
    CompanyMembershipFactory(user=user, company=requester_company)

    legacy_result = SearchResult.objects.create(
        keyword="old-query",
        channel_id="UC_LEGACY_ROW",
        channel_name="Legacy Channel",
        company=None,
    )

    csv_content = "Channel ID,Query\nUC_LEGACY_ROW,new-query\n"
    csv_file = SimpleUploadedFile("channels.csv", csv_content.encode("utf-8"), content_type="text/csv")

    client.force_login(user)
    response = client.post(
        reverse("core:upload"),
        data={"file": csv_file},
    )

    assert response.status_code == 302

    legacy_result.refresh_from_db()
    assert legacy_result.keyword == "old-query"
    assert legacy_result.company_id is None

    requester_copy = SearchResult.objects.get(channel_id="UC_LEGACY_ROW", company=requester_company)
    assert requester_copy.keyword == "new-query"
    assert SearchResult.objects.filter(channel_id="UC_LEGACY_ROW").count() == 2


def test_upload_refresh_creates_company_scoped_row(client, settings, monkeypatch):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = False

    user = UserFactory()
    requester_company = CompanyFactory(slug="upload-refresh-requester")
    CompanyMembershipFactory(user=user, company=requester_company)

    class DummyYouTubeService:
        def __init__(self, user=None, company=None):
            self.user = user
            self.company = company

        def get_channel_details(self, channel_id):
            return {
                "channel_id": channel_id,
                "channel_name": "Refreshed Channel",
                "channel_country": "US",
                "channel_language": "en",
                "subscriber_count": 2200,
                "videos_count_last_month": 4,
                "avg_views_last_month": 100,
                "max_views": 200,
                "median_views": 150,
                "p90_views": 180,
                "p30_views": 120,
                "median_comments": 10,
                "comments_views_ratio": 0.1,
                "is_eligible": False,
                "platform": "youtube",
            }

    monkeypatch.setattr(upload_views_module, "YouTubeService", DummyYouTubeService)

    csv_content = "Channel ID,Query\nUC_REFRESH_LEGACY,refresh-query\n"
    csv_file = SimpleUploadedFile("channels.csv", csv_content.encode("utf-8"), content_type="text/csv")

    client.force_login(user)
    response = client.post(
        reverse("core:upload"),
        data={"file": csv_file, "refresh_data": "on"},
    )

    assert response.status_code == 302
    created = SearchResult.objects.get(channel_id="UC_REFRESH_LEGACY")
    assert created.company_id == requester_company.id
    assert created.keyword == "refresh-query"


def test_upload_does_not_update_other_company_row_when_write_flag_disabled(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = False

    user = UserFactory()
    requester_company = CompanyFactory(slug="upload-write-off-requester")
    backfilled_company = CompanyFactory(slug="upload-write-off-backfilled")
    CompanyMembershipFactory(user=user, company=requester_company)

    existing = SearchResult.objects.create(
        keyword="old-query",
        channel_id="UC_BACKFILLED_ROW",
        channel_name="Backfilled Channel",
        company=backfilled_company,
    )

    csv_content = "Channel ID,Query\nUC_BACKFILLED_ROW,new-query\n"
    csv_file = SimpleUploadedFile("channels.csv", csv_content.encode("utf-8"), content_type="text/csv")

    client.force_login(user)
    response = client.post(
        reverse("core:upload"),
        data={"file": csv_file},
    )

    assert response.status_code == 302

    existing.refresh_from_db()
    assert existing.keyword == "old-query"
    assert existing.company_id == backfilled_company.id

    requester_copy = SearchResult.objects.get(channel_id="UC_BACKFILLED_ROW", company=requester_company)
    assert requester_copy.keyword == "new-query"
    assert SearchResult.objects.filter(channel_id="UC_BACKFILLED_ROW").count() == 2


def test_upload_write_scope_does_not_depend_on_read_flag(client, settings):
    settings.MULTI_COMPANY_READ = False
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    requester_company = CompanyFactory(slug="upload-read-off-requester")
    other_company = CompanyFactory(slug="upload-read-off-other")
    CompanyMembershipFactory(user=user, company=requester_company)

    existing_other = SearchResult.objects.create(
        keyword="old-query",
        channel_id="UC_READ_OFF_SCOPE",
        channel_name="Other Tenant Channel",
        company=other_company,
    )

    csv_content = "Channel ID,Query\nUC_READ_OFF_SCOPE,new-query\n"
    csv_file = SimpleUploadedFile("channels.csv", csv_content.encode("utf-8"), content_type="text/csv")

    client.force_login(user)
    response = client.post(
        reverse("core:upload"),
        data={"file": csv_file},
    )

    assert response.status_code == 302

    existing_other.refresh_from_db()
    assert existing_other.keyword == "old-query"
    requester_copy = SearchResult.objects.get(channel_id="UC_READ_OFF_SCOPE", company=requester_company)
    assert requester_copy.keyword == "new-query"
