from types import SimpleNamespace

import pytest

from core.views.keywords import _get_or_create_keyword_group_for_request
from core.tests.factories import CompanyFactory, KeywordGroupFactory, UserFactory


pytestmark = pytest.mark.django_db


def _request(user, active_company):
    return SimpleNamespace(user=user, active_company=active_company)


def test_group_creation_handles_global_name_collision_with_suffix(settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    other_company = CompanyFactory(slug="other-co")
    active_company = CompanyFactory(slug="target-co")
    user = UserFactory()
    existing = KeywordGroupFactory(name="Gaming", company=other_company)

    group = _get_or_create_keyword_group_for_request(_request(user, active_company), "Gaming")

    assert group.id != existing.id
    assert group.company_id == active_company.id
    assert group.name.startswith("Gaming")


def test_group_creation_uses_exact_name_when_available(settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = True

    active_company = CompanyFactory(slug="target-co")
    user = UserFactory()

    group = _get_or_create_keyword_group_for_request(_request(user, active_company), "Finance")

    assert group.company_id == active_company.id
    assert group.name == "Finance"
