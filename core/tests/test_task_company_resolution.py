from types import SimpleNamespace

import pytest

from core.tasks import _resolve_keyword_execution_company
from core.tests.factories import CompanyFactory


pytestmark = pytest.mark.django_db


def test_resolve_keyword_execution_company_returns_clipwise_for_legacy_null_company():
    keyword_stub = SimpleNamespace(company=None)

    company = _resolve_keyword_execution_company(keyword_stub)

    assert company.slug == "clipwise"


def test_resolve_keyword_execution_company_keeps_explicit_company():
    company = CompanyFactory(slug="explicit-owner")
    keyword_stub = SimpleNamespace(company=company)

    resolved = _resolve_keyword_execution_company(keyword_stub)

    assert resolved.id == company.id
