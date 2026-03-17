import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import Keyword
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_csv_import_persists_active_company_for_created_keyword(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    company = CompanyFactory(slug="keyword-upload-company")
    CompanyMembershipFactory(user=user, company=company)

    client.force_login(user)
    _set_active_company(client, company)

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
    assert payload["created"] == 1
    assert payload["errors"] == 0

    keyword = Keyword.objects.get(phrase="gaming", language="en", owner=user)
    assert keyword.company_id == company.id


def test_csv_import_cross_company_duplicate_for_same_owner_creates_company_scoped_row(client, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    user = UserFactory()
    company_a = CompanyFactory(slug="keyword-company-a")
    company_b = CompanyFactory(slug="keyword-company-b")
    CompanyMembershipFactory(user=user, company=company_a)
    CompanyMembershipFactory(user=user, company=company_b)

    existing_keyword = Keyword.objects.create(
        use_case="ugc",
        phrase="gaming",
        language="en",
        owner=user,
        group=None,
        company=company_a,
        regions=["US"],
        max_results=80,
        days_before=90,
        status=Keyword.STATUS_ACTIVE,
        platform="youtube",
    )

    client.force_login(user)
    _set_active_company(client, company_b)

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
    assert payload["created"] == 1
    assert payload["skipped"] == 0
    assert payload["errors"] == 0

    existing_keyword.refresh_from_db()
    assert existing_keyword.company_id == company_a.id
    assert Keyword.objects.filter(phrase="gaming", language="en", owner=user).count() == 2
    assert Keyword.objects.filter(
        phrase="gaming",
        language="en",
        owner=user,
        company=company_b,
    ).exists()
