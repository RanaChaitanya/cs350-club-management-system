from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.MemberLoginView.as_view(), name="login"),
    path("logout/", views.MemberLogoutView.as_view(), name="logout"),
    path("signup/", views.SignupView.as_view(), name="signup"),
    path("me/", views.MyPageView.as_view(), name="my_page"),
    path("members/", views.MembersView.as_view(), name="members"),
    path(
        "members/invitations/<str:code>/cancel/",
        views.InvitationCancelView.as_view(),
        name="invitation_cancel",
    ),
]
