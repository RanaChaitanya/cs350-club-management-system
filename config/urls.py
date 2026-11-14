from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("notifications/", include("notifications.urls")),
    path("items/", include("items.urls")),
    path("rentals/", include("rentals.urls")),
    path("returns/", include("returns.urls")),
    path("", include("core.urls")),
]
