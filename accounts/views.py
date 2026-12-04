from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import TemplateView

from core.models import Invitation, Member
from core.permissions import ManagerRequiredMixin

from .forms import InvitationForm, SignupForm
from .services import InvitationError, cancel_invitation, issue_invitation, redeem_invitation


class MemberLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class MemberLogoutView(LogoutView):
    next_page = "accounts:login"


class SignupView(View):
    """SCR-01 Sign up with a single-use invitation code (SRS 2.3)."""

    template_name = "accounts/signup.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("items:list")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, {"form": SignupForm()})

    def post(self, request):
        form = SignupForm(request.POST)
        if form.is_valid():
            try:
                member = redeem_invitation(
                    code=form.cleaned_data["code"],
                    user_id=form.cleaned_data["user_id"],
                    name=form.cleaned_data["name"],
                    password=form.cleaned_data["password1"],
                    contact_number=form.cleaned_data["contact_number"],
                )
            except InvitationError as exc:
                form.add_error(None, exc.message)
            else:
                login(request, member)
                messages.success(
                    request,
                    _("Welcome, %(name)s. Your account is ready.") % {"name": member.name},
                )
                return redirect("items:list")

        return render(request, self.template_name, {"form": form})


class MyPageView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/my_page.html"
    extra_context = {"active_nav": "profile"}


class MembersView(ManagerRequiredMixin, View):
    """SCR-12 Member management and invitation issuing."""

    template_name = "accounts/members.html"

    def _context(self, form=None):
        return {
            "active_nav": "manage",
            "form": form or InvitationForm(),
            "members": Member.objects.order_by("role", "user_id"),
            "invitations": Invitation.objects.select_related("issued_by", "used_by").order_by(
                "-issued_at"
            ),
            "now": timezone.now(),
        }

    def get(self, request):
        return render(request, self.template_name, self._context())

    def post(self, request):
        form = InvitationForm(request.POST)
        if form.is_valid():
            try:
                invitation = issue_invitation(
                    manager=request.user,
                    expires_at=form.cleaned_data["expires_at"],
                    note=form.cleaned_data["note"],
                )
            except InvitationError as exc:
                form.add_error(None, exc.message)
            else:
                messages.success(
                    request,
                    _("Invitation %(code)s created.") % {"code": invitation.code},
                )
                return redirect("accounts:members")

        return render(request, self.template_name, self._context(form))


class InvitationCancelView(ManagerRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, code):
        try:
            cancel_invitation(manager=request.user, code=code)
        except InvitationError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, _("Invitation %(code)s cancelled.") % {"code": code})
        return redirect("accounts:members")
