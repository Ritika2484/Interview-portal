from django.conf import settings
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import SpectacularSwaggerView


@method_decorator([never_cache, ensure_csrf_cookie], name="get")
class AccountSwaggerView(SpectacularSwaggerView):
    template_name_js = "accounts/swagger_ui.js"

    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response.data.update(
            csrf_cookie_name=settings.CSRF_COOKIE_NAME,
            csrf_url=reverse("accounts:csrf"),
        )
        return response
