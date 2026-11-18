from django.urls import path
from . import views

app_name = "rentals"

urlpatterns = [
    path("my/", views.MyRentalsView.as_view(), name="my_rentals"),
    path("manage/", views.RequestManagementView.as_view(), name="manage_requests"),
    path("<int:pk>/handover/", views.HandoverView.as_view(), name="handover"),
]