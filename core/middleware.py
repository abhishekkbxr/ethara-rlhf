from core.company_context import get_active_company_for_user


class ActiveCompanyMiddleware:
    """
    Attach resolved active company to request for gradual tenant-aware adoption.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        preferred_company_id = request.session.get("active_company_id")
        request.active_company = get_active_company_for_user(
            request.user, preferred_company_id=preferred_company_id
        )
        return self.get_response(request)
