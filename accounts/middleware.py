from django.conf import settings
from django.utils.cache import patch_cache_control


class NoStoreAuthenticatedMiddleware:
    """Prevent browsers from caching authenticated HTML pages in bfcache."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        static_url = settings.STATIC_URL or "/static/"
        if (
            user is not None
            and user.is_authenticated
            and not request.path.startswith(static_url)
        ):
            patch_cache_control(
                response,
                no_store=True,
                no_cache=True,
                must_revalidate=True,
                max_age=0,
            )
            response["Pragma"] = "no-cache"
        return response
