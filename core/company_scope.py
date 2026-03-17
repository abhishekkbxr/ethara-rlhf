from django.db.models import Q

from core.company_context import CLIPWISE_COMPANY_SLUG


def is_multi_company_read_enabled():
    return True


def is_multi_company_write_enabled():
    return True


def scoped_queryset(queryset, request, field_name="company"):
    """
    Scope queryset by request.active_company.
    Clipwise can see both explicit Clipwise rows and legacy null rows.
    """
    active_company = getattr(request, "active_company", None)
    if not active_company:
        return queryset

    company_filter = {field_name: active_company}
    if active_company.slug == CLIPWISE_COMPANY_SLUG:
        legacy_filter = {f"{field_name}__isnull": True}
        return queryset.filter(Q(**company_filter) | Q(**legacy_filter))

    return queryset.filter(**company_filter)


def assign_company_for_write(instance, request, force=False):
    """
    Assign active company for new/updated objects.
    """
    active_company = getattr(request, "active_company", None)
    if active_company and getattr(instance, "company_id", None) is None:
        instance.company = active_company
    return instance
