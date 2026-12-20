"""Revoke viewer cookies after CARE accepts a JWT logout."""

from config.auth_views import LogoutView

from .signals import revoke_viewer_sessions


def viewer_logout(get_response):
    def middleware(request):
        response = get_response(request)
        # CARE's JWT endpoint does not call django.contrib.auth.logout().
        # The login and logout routes share a URL name, so match the view.
        if (
            request.method == "POST"
            and response.status_code == 200
            and request.resolver_match is not None
            and getattr(request.resolver_match.func, "view_class", None) is LogoutView
            and request.user.is_authenticated
        ):
            revoke_viewer_sessions(request.user)
        return response

    return middleware
