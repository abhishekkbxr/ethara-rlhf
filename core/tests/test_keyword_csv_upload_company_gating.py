import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import Keyword
from core.tests.factories import UserFactory


pytestmark = pytest.mark.django_db


def test_csv_import_assigns_clipwise_company_for_legacy_keyword(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    client.force_login(user)
    legacy_keyword = Keyword.objects.create(
        use_case="ugc",
        phrase="gaming",
        language="en",
        owner=user,
        group=None,
        company=None,
        regions=["US"],
        max_results=80,
        days_before=90,
        status=Keyword.STATUS_ACTIVE,
        platform="youtube",
    )

    csv_content = "Usecase,Keyword Group,Keyword,Language\nugc,,gaming,en\n"
    csv_file = SimpleUploadedFile(
        "keywords.csv",
        csv_content.encode("utf-8"),
        content_type="text/csv",
    )

    response = client.post(reverse("core:upload_keywords_csv"), {"csv_file": csv_file})

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["created"] == 0
    assert payload["skipped"] == 1
    assert payload["errors"] == 0

    legacy_keyword.refresh_from_db()
    assert legacy_keyword.company is not None
    assert legacy_keyword.company.slug == "clipwise"
