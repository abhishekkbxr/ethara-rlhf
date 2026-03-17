import pytest
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory

from core.admin import CompanyAdmin
from core.models import Company
from core.tests.factories import CompanyFactory, UserFactory


pytestmark = pytest.mark.django_db


def _admin_request(user):
    request = RequestFactory().post("/admin/core/company/")
    request.user = user
    return request


def test_company_admin_approve_action_updates_status(monkeypatch):
    actor = UserFactory(is_staff=True, is_superuser=True)
    company = CompanyFactory(status=Company.STATUS_PENDING, approved_by=None, approved_at=None, is_active=False)
    admin = CompanyAdmin(Company, AdminSite())
    monkeypatch.setattr(admin, "message_user", lambda *args, **kwargs: None)

    admin.approve_companies(_admin_request(actor), Company.objects.filter(pk=company.pk))
    company.refresh_from_db()

    assert company.status == Company.STATUS_APPROVED
    assert company.is_active is True
    assert company.approved_by_id == actor.id
    assert company.approved_at is not None


def test_company_admin_reject_action_updates_status(monkeypatch):
    actor = UserFactory(is_staff=True, is_superuser=True)
    company = CompanyFactory(status=Company.STATUS_PENDING, approved_by=None, approved_at=None, is_active=True)
    admin = CompanyAdmin(Company, AdminSite())
    monkeypatch.setattr(admin, "message_user", lambda *args, **kwargs: None)

    admin.reject_companies(_admin_request(actor), Company.objects.filter(pk=company.pk))
    company.refresh_from_db()

    assert company.status == Company.STATUS_REJECTED
    assert company.is_active is False
    assert company.approved_by_id == actor.id
    assert company.approved_at is not None
