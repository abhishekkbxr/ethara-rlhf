import pytest
from django.urls import reverse

from core.models import Keyword
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, KeywordGroupFactory, UserFactory


pytestmark = pytest.mark.django_db


def _set_active_company(client, company):
    session = client.session
    session["active_company_id"] = company.id
    session.save()


def test_keyword_manager_scopes_filter_metadata_to_active_company(client):
    user = UserFactory()
    active_company = CompanyFactory(slug="keywords-active")
    other_company = CompanyFactory(slug="keywords-other")
    active_group = KeywordGroupFactory(company=active_company, owner=user, name="Active Group")
    other_group = KeywordGroupFactory(company=other_company, name="Other Group")
    CompanyMembershipFactory(user=user, company=active_company)

    Keyword.objects.create(
        phrase="creator active",
        language="en",
        owner=user,
        company=active_company,
        group=active_group,
        use_case="Lead Gen",
    )
    Keyword.objects.create(
        phrase="creator other",
        language="en",
        owner=UserFactory(),
        company=other_company,
        group=other_group,
        use_case="Other Use Case",
    )

    client.force_login(user)
    _set_active_company(client, active_company)

    response = client.get(reverse("core:keyword_manager"))

    assert response.status_code == 200
    assert response.context["use_cases"] == ["Lead Gen"]
    assert [group["name"] for group in response.context["keyword_groups"]] == ["Active Group"]
