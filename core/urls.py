from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.SetupView.as_view(), name="setup"),
    path("manage/", views.ManageView.as_view(), name="manage"),
]
