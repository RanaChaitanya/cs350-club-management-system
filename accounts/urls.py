from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.MemberLoginView.as_view(), name="login"),
    path("logout/", views.MemberLogoutView.as_view(), name="logout"),
    path("signup/", views.SignupView.as_view(), name="signup"),
    path("me/", views.MyPageView.as_view(), name="my_page"),
    path("me/password/", views.MemberPasswordChangeView.as_view(), name="password_change"),
    path("members/", views.MembersView.as_view(), name="members"),
    path("members/<int:pk>/<str:action>/", views.MemberActionView.as_view(), name="member_action"),
    path(
        "invitations/<str:code>/cancel/",
        views.InvitationCancelView.as_view(),
        name="invitation_cancel",
    ),
]
