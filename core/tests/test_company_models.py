import pytest
from django.db import IntegrityError

from core.models import Company, CompanyMembership
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_company_defaults_are_pending_and_active():
    company = CompanyFactory()

    assert company.status == Company.STATUS_PENDING
    assert company.is_active is True


def test_user_can_belong_to_multiple_companies_with_same_login():
    user = UserFactory()
    membership_one = CompanyMembershipFactory(user=user)
    membership_two = CompanyMembershipFactory(user=user)

    assert membership_one.company_id != membership_two.company_id
    assert CompanyMembership.objects.filter(user=user).count() == 2


def test_membership_is_unique_per_company_and_user():
    company = CompanyFactory()
    user = UserFactory()
    CompanyMembershipFactory(company=company, user=user)

    with pytest.raises(IntegrityError):
        CompanyMembershipFactory(company=company, user=user)
