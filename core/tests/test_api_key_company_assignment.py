import pytest
import importlib
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory
from django.urls import reverse

from core.admin import YouTubeApiKeyAdmin
from core.models import YouTubeApiKey
from core.tests.factories import CompanyFactory, CompanyMembershipFactory, UserFactory
from core.utils.api_key_switcher import should_reset_keys


pytestmark = pytest.mark.django_db


def test_company_user_api_key_create_assigns_active_company_even_when_write_flag_off(client, monkeypatch, settings):
    settings.MULTI_COMPANY_READ = True
    settings.MULTI_COMPANY_WRITE = False

    user = UserFactory()
    company = CompanyFactory(slug="agency-keys")
    CompanyMembershipFactory(user=user, company=company)

    monkeypatch.setattr("core.forms.validate_api_key", lambda key: (True, None))
    api_keys_module = importlib.import_module("core.views.api_keys")
    monkeypatch.setattr(api_keys_module, "validate_api_key", lambda key: (True, None))

    client.force_login(user)
    response = client.post(
        reverse("core:api_keys"),
        data={
            "key": "AIzaSyCompanyScopedKey123",
            "language": "en",
            "is_active": "on",
            "is_available": "on",
        },
    )

    assert response.status_code == 302
    api_key = YouTubeApiKey.objects.get(key="AIzaSyCompanyScopedKey123")
    assert api_key.company_id == company.id


def test_admin_api_key_save_defaults_to_clipwise_when_company_missing():
    admin_user = UserFactory(is_staff=True, is_superuser=True, email="admin@clipwise.ai")
    request = RequestFactory().post("/admin/core/youtubeapikey/add/")
    request.user = admin_user
    model_admin = YouTubeApiKeyAdmin(YouTubeApiKey, AdminSite())

    api_key = YouTubeApiKey(
        key="AIzaSyAdminDefaultCompany123",
        added_by="",
        language="en",
        is_active=True,
        is_available=True,
    )
    model_admin.save_model(request, api_key, form=None, change=False)

    saved = YouTubeApiKey.objects.get(pk=api_key.pk)
    assert saved.company is not None
    assert saved.company.slug == "clipwise"


def test_admin_api_key_save_keeps_explicit_company():
    admin_user = UserFactory(is_staff=True, is_superuser=True, email="admin@clipwise.ai")
    request = RequestFactory().post("/admin/core/youtubeapikey/add/")
    request.user = admin_user
    model_admin = YouTubeApiKeyAdmin(YouTubeApiKey, AdminSite())

    target_company = CompanyFactory(slug="target-seeded-co")
    api_key = YouTubeApiKey(
        key="AIzaSyAdminExplicitCompany123",
        company=target_company,
        added_by="ops@clipwise.ai",
        language="en",
        is_active=True,
        is_available=True,
    )
    model_admin.save_model(request, api_key, form=None, change=False)

    saved = YouTubeApiKey.objects.get(pk=api_key.pk)
    assert saved.company_id == target_company.id


def test_clipwise_company_can_read_legacy_null_api_keys():
    clipwise = CompanyFactory(slug="clipwise")
    legacy_key = YouTubeApiKey.objects.create(
        key="AIzaSyLegacyNullCompanyKey123",
        company=None,
        added_by="legacy@clipwise.ai",
        language="en",
        is_active=True,
        is_available=True,
        is_valid=True,
    )

    resolved = YouTubeApiKey.get_active_key(company=clipwise)
    assert resolved is not None
    assert resolved.id == legacy_key.id


def test_external_company_cannot_read_legacy_null_api_keys():
    external = CompanyFactory(slug="external-agency")
    YouTubeApiKey.objects.create(
        key="AIzaSyLegacyNullCompanyKey456",
        company=None,
        added_by="legacy@clipwise.ai",
        language="en",
        is_active=True,
        is_available=True,
        is_valid=True,
    )

    resolved = YouTubeApiKey.get_active_key(company=external)
    assert resolved is None


def test_should_reset_keys_clipwise_uses_legacy_null_fallback():
    clipwise = CompanyFactory(slug="clipwise")
    YouTubeApiKey.objects.create(
        key="AIzaSyLegacyNullKeyForResetCheck001",
        company=None,
        added_by="legacy@clipwise.ai",
        language="en",
        is_active=False,
        is_available=True,
        is_valid=True,
    )

    assert should_reset_keys(company=clipwise) is False
