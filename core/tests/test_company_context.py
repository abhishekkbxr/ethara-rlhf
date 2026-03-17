import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory

from core.company_context import (
    CLIPWISE_COMPANY_SLUG,
    get_active_company_for_user,
    get_or_create_clipwise_company,
)
from core.middleware import ActiveCompanyMiddleware
from core.models import CompanyMembership
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory


pytestmark = pytest.mark.django_db


def test_get_or_create_clipwise_company_returns_approved_active_company():
    company = get_or_create_clipwise_company()

    assert company.slug == CLIPWISE_COMPANY_SLUG
    assert company.is_active is True


def test_active_company_uses_membership_company():
    membership = CompanyMembershipFactory()

    active_company = get_active_company_for_user(membership.user)

    assert active_company.id == membership.company_id


def test_active_company_uses_preferred_company_when_member():
    user = UserFactory()
    membership_a = CompanyMembershipFactory(user=user)
    membership_b = CompanyMembershipFactory(user=user)

    active_company = get_active_company_for_user(user, preferred_company_id=membership_b.company_id)

    assert active_company.id == membership_b.company_id
    assert active_company.id != membership_a.company_id


def test_active_company_falls_back_to_clipwise_for_user_without_membership():
    user = UserFactory()

    active_company = get_active_company_for_user(user)

    assert active_company.slug == CLIPWISE_COMPANY_SLUG
    assert CompanyMembership.objects.filter(user=user).count() == 0


def test_active_company_returns_none_for_anonymous():
    active_company = get_active_company_for_user(AnonymousUser())

    assert active_company is None


def test_middleware_attaches_active_company_from_session_choice():
    user = UserFactory()
    membership_a = CompanyMembershipFactory(user=user)
    membership_b = CompanyMembershipFactory(user=user)
    request = RequestFactory().get("/")
    request.user = user
    SessionMiddleware(lambda req: HttpResponse("ok")).process_request(request)
    request.session["active_company_id"] = membership_b.company_id
    request.session.save()

    middleware = ActiveCompanyMiddleware(lambda req: HttpResponse("ok"))
    middleware(request)

    assert request.active_company.id == membership_b.company_id
    assert request.active_company.id != membership_a.company_id
