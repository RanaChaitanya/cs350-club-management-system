from django.urls import path
from . import views

app_name = "rentals"

urlpatterns = [
    path("my/", views.MyRentalsView.as_view(), name="my_rentals"),
    path("manage/", views.RequestManagementView.as_view(), name="manage_requests"),
    path("<int:pk>/", views.RentalDetailView.as_view(), name="detail"),
    path("<int:pk>/handover/", views.HandoverView.as_view(), name="handover"),
    path("request/<int:item_id>/", views.RequestRentalView.as_view(), name="request"),
    path("<int:pk>/cancel/", views.CancelRentalView.as_view(), name="cancel"),
    path("<int:pk>/approve/", views.ApproveRentalView.as_view(), name="approve"),
    path("<int:pk>/reject/", views.RejectRentalView.as_view(), name="reject"),
    path("<int:pk>/revoke/", views.RevokeApprovalView.as_view(), name="revoke"),
    path("photos/<int:pk>/", views.RentalPhotoView.as_view(), name="photo"),
]
