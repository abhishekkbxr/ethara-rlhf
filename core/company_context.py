from __future__ import annotations

from typing import Optional

from django.contrib.auth.models import AnonymousUser, User
from django.db import transaction

from core.models import Company, CompanyMembership


CLIPWISE_COMPANY_SLUG = "clipwise"
CLIPWISE_COMPANY_NAME = "Clipwise"


def get_or_create_clipwise_company() -> Company:
    """
    Return the default internal company used as a safe fallback during migration.
    """
    with transaction.atomic():
        company, _ = Company.objects.get_or_create(
            slug=CLIPWISE_COMPANY_SLUG,
            defaults={
                "name": CLIPWISE_COMPANY_NAME,
                "status": Company.STATUS_APPROVED,
                "is_active": True,
            },
        )
    return company


def get_active_company_for_user(user: User, preferred_company_id: Optional[int] = None) -> Optional[Company]:
    """
    Resolve active company for a logged-in user.
    Priority:
    1) Requested company from session (if user has active membership)
    2) First active membership company
    3) Clipwise fallback (for backward compatibility during migration)
    """
    if not user or isinstance(user, AnonymousUser) or not user.is_authenticated:
        return None

    memberships = CompanyMembership.objects.select_related("company").filter(
        user=user,
        is_active=True,
        company__is_active=True,
    )

    if preferred_company_id:
        preferred = memberships.filter(company_id=preferred_company_id).first()
        if preferred:
            return preferred.company

    first_membership = memberships.first()
    if first_membership:
        return first_membership.company

    return get_or_create_clipwise_company()
