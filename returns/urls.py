from django.urls import path
from . import views

app_name = "returns"

urlpatterns = [
    path(
        "check-in/",
        views.CheckInView.as_view(),
        name="check_in",
    ),
    path(
        "overdue/",
        views.OverdueView.as_view(),
        name="overdue",
    ),
    path(
        "history/",
        views.RentalHistoryView.as_view(),
        name="history",
    ),
    path(
        "<int:pk>/request/",
        views.ReturnRequestView.as_view(),
        name="request",
    ),
    path(
        "<int:pk>/cancel/",
        views.CancelReturnRequestView.as_view(),
        name="cancel_request",
    ),
    path(
        "<int:pk>/check-in/",
        views.CheckInDetailView.as_view(),
        name="check_in_detail",
    ),
    path(
        "<int:pk>/reject/",
        views.RejectReturnRequestView.as_view(),
        name="reject_request",
    ),
]