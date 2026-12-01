from django.urls import path

from . import views

app_name = "items"

urlpatterns = [
    path("", views.ItemListView.as_view(), name="list"),
    path("<int:pk>/", views.ItemDetailView.as_view(), name="detail"),
    path("photos/<int:pk>/", views.ItemPhotoView.as_view(), name="photo"),
    path("manage/", views.ItemManageView.as_view(), name="manage"),
    path("manage/new/", views.ItemCreateView.as_view(), name="create"),
    path("manage/<int:pk>/edit/", views.ItemEditView.as_view(), name="edit"),
    path(
        "manage/<int:pk>/unavailable/",
        views.MarkUnavailableView.as_view(),
        name="mark_unavailable",
    ),
    path(
        "manage/<int:pk>/available/",
        views.MarkAvailableView.as_view(),
        name="mark_available",
    ),
    path("manage/<int:pk>/label/", views.ItemLabelView.as_view(), name="label"),
]
