"""RiderGuard URL configuration."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.urls import include, path, re_path
from django.views.static import serve
from django.views.generic import TemplateView

from dashboard import views as dashboard_views

urlpatterns = [
    path("", TemplateView.as_view(template_name="home.html"), name="home"),
    path("accounts/", include("accounts.urls")),
    path("dashboard/", dashboard_views.dashboard_redirect, name="dashboard"),
    path("dashboard/", include("dashboard.urls")),
    path("panel/", include("adminpanel.urls")),
    path("trips/", include("trips.urls")),
]



@login_required
def protected_media(request, path):
    """Serve uploaded profile photos to logged-in users only, with DEBUG on or off.

    Receipt photos are NOT in MEDIA_ROOT; they are encrypted and served by trips:receipt.
    """
    if not path.startswith("profile_photos/"):
        raise Http404
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns += [
    re_path(r"^media/(?P<path>.+)$", protected_media, name="protected_media"),
]
