from django.urls import path
from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.InboxView.as_view(), name="inbox"),
    path("mark-all-read/", views.MarkAllReadView.as_view(), name="mark_all_read"),
    path("<int:pk>/open/", views.OpenNotificationView.as_view(), name="open"),
]
