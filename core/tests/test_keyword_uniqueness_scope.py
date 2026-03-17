import pytest
from django.db import IntegrityError

from core.models import Keyword
from core.tests.factories import CompanyFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_keyword_allows_same_owner_phrase_language_across_companies():
    user = UserFactory()
    company_a = CompanyFactory(slug="keyword-uniq-a")
    company_b = CompanyFactory(slug="keyword-uniq-b")

    Keyword.objects.create(
        phrase="gaming",
        language="en",
        owner=user,
        company=company_a,
    )
    Keyword.objects.create(
        phrase="gaming",
        language="en",
        owner=user,
        company=company_b,
    )

    assert Keyword.objects.filter(phrase="gaming", language="en", owner=user).count() == 2


def test_keyword_rejects_duplicate_phrase_language_owner_within_same_company():
    user = UserFactory()
    company = CompanyFactory(slug="keyword-uniq-same-company")

    Keyword.objects.create(
        phrase="gaming",
        language="en",
        owner=user,
        company=company,
    )

    with pytest.raises(IntegrityError):
        Keyword.objects.create(
            phrase="gaming",
            language="en",
            owner=user,
            company=company,
        )


def test_keyword_rejects_duplicate_legacy_null_company_row():
    user = UserFactory()

    Keyword.objects.create(
        phrase="gaming",
        language="en",
        owner=user,
        company=None,
    )

    with pytest.raises(IntegrityError):
        Keyword.objects.create(
            phrase="gaming",
            language="en",
            owner=user,
            company=None,
        )
