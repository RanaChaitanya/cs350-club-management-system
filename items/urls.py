from django.urls import path

from . import views

app_name = "items"

urlpatterns = [
    path("", views.ItemListView.as_view(), name="list"),
    path("photos/<int:pk>/", views.ItemPhotoView.as_view(), name="photo"),
    path("manage/", views.ItemManageView.as_view(), name="manage"),
    path("<int:pk>/", views.ItemDetailView.as_view(), name="detail"),
]
