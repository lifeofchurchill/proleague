from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Django admin: registering clubs, team sheets, editing results
    path("admin/", admin.site.urls),
    # Everything else (public pages + the staff control room)
    path("", include("league.urls")),
]
