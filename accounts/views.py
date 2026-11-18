from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.views.generic import TemplateView
from core.permissions import ManagerRequiredMixin

class MemberLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

class MemberLogoutView(LogoutView):
    next_page = "accounts:login"

class SignupView(TemplateView):
    template_name = "accounts/signup.html"

class MyPageView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/my_page.html"
    extra_context = {"active_nav": "profile"}

class MembersView(ManagerRequiredMixin, TemplateView):
    template_name = "accounts/members.html"
    extra_context = {"active_nav": "manage"}
