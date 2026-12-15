from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.forms import Form
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.generic import FormView

from core.models import Invitation, Member
from core.permissions import ManagerRequiredMixin

from . import services
from .forms import (
    ContactForm,
    InvitationIssueForm,
    MemberActionForm,
    MemberPasswordChangeForm,
    SignupForm,
)


class MemberLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class MemberLogoutView(LogoutView):
    next_page = "accounts:login"


class FocusInvalidFieldMixin:
    def form_invalid(self, form):
        invalid_field = next((field for field in form.visible_fields() if field.errors), None)
        if invalid_field is not None:
            for field in form.fields.values():
                field.widget.attrs.pop("autofocus", None)
            invalid_field.field.widget.attrs["autofocus"] = True
        return super().form_invalid(form)


class SignupView(FocusInvalidFieldMixin, FormView):
    template_name = "accounts/signup.html"
    form_class = SignupForm
    success_url = reverse_lazy("accounts:login")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("accounts:my_page")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            services.register_member(
                member=form.save(commit=False), code=form.cleaned_data["invitation_code"]
            )
        except services.AccountActionError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(self.request, _("Your account was created. Log in with your user ID."))
        return super().form_valid(form)


class MyPageView(LoginRequiredMixin, FocusInvalidFieldMixin, FormView):
    template_name = "accounts/my_page.html"
    extra_context = {"active_nav": "profile"}
    form_class = ContactForm
    success_url = reverse_lazy("accounts:my_page")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "instance": self.request.user}

    def form_valid(self, form):
        # Only write the contact field, never a stale role/password/active flag.
        member = form.save(commit=False)
        member.save(update_fields=["contact_number"])
        messages.success(self.request, _("Your contact number was updated."))
        return super().form_valid(form)


class MemberPasswordChangeView(FocusInvalidFieldMixin, PasswordChangeView):
    template_name = "accounts/password_change.html"
    extra_context = {"active_nav": "profile"}
    success_url = reverse_lazy("accounts:my_page")
    form_class = MemberPasswordChangeForm

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Your password was changed."))
        return response


class MembersView(ManagerRequiredMixin, FormView):
    template_name = "accounts/members.html"
    extra_context = {"active_nav": "manage"}
    form_class = InvitationIssueForm
    success_url = reverse_lazy("accounts:members")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get("q", "").strip()[:100]
        members = Member.objects.annotate(
            active_rental_count=Count(
                "rentals", filter=Q(rentals__status__in=services.DEACTIVATION_BLOCKING_STATUSES)
            )
        ).order_by("name", "pk")
        if query:
            members = members.filter(Q(user_id__icontains=query) | Q(name__icontains=query))
        state = self.request.GET.get("state", "active")
        if state not in ("active", "inactive", "all"):
            state = "active"
        if state != "all":
            members = members.filter(is_active=state == "active")
        invitations = Invitation.objects.select_related("issued_by", "used_by").order_by(
            "-issued_at", "code"
        )
        invite_page = Paginator(invitations, 20).get_page(self.request.GET.get("invitations_page"))
        now = timezone.now()
        for invitation in invite_page:
            invitation.effective_status = services.invitation_status(invitation, now=now)
        context.update(
            member_page=Paginator(members, 20).get_page(self.request.GET.get("members_page")),
            invitation_page=invite_page,
            search_query=query,
            member_state=state,
        )
        return context

    def form_valid(self, form):
        try:
            invitation = services.issue_invitation(
                actor=self.request.user, note=form.cleaned_data["note"]
            )
        except services.AccountActionError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(
            self.request,
            _("Invitation code %(code)s expires in seven days.") % {"code": invitation.code},
        )
        return super().form_valid(form)


class InvitationCancelView(ManagerRequiredMixin, FormView):
    template_name = "accounts/confirm_action.html"
    # The empty form still provides normal CSRF-protected POST confirmation.
    form_class = Form
    success_url = reverse_lazy("accounts:members")
    extra_context = {"active_nav": "manage"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invitation = get_object_or_404(Invitation, pk=self.kwargs["code"])
        context.update(
            action_title=_("Cancel invitation"),
            action_description=_("Cancel invitation %(code)s? It will no longer allow sign-up.")
            % {"code": invitation.code},
        )
        return context

    def form_valid(self, form):
        try:
            services.cancel_invitation(actor=self.request.user, code=self.kwargs["code"])
        except services.AccountActionError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(self.request, _("Invitation cancelled."))
        return super().form_valid(form)


MEMBER_ACTION_LABELS = {
    "grant": gettext_lazy("Grant manager role"),
    "revoke": gettext_lazy("Revoke manager role"),
    "deactivate": gettext_lazy("Deactivate member"),
}


class MemberActionView(ManagerRequiredMixin, FormView):
    template_name = "accounts/confirm_action.html"
    form_class = MemberActionForm
    success_url = reverse_lazy("accounts:members")
    extra_context = {"active_nav": "manage"}

    def get_initial(self):
        if self.kwargs["action"] not in MEMBER_ACTION_LABELS:
            raise Http404
        self.target = get_object_or_404(Member, pk=self.kwargs["pk"])
        return {"expected_role": self.target.role, "expected_active": self.target.is_active}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            action_title=MEMBER_ACTION_LABELS[self.kwargs["action"]],
            action_description=_("Account: %(name)s (%(user_id)s).")
            % {"name": self.target.name, "user_id": self.target.user_id},
            deactivation=self.kwargs["action"] == "deactivate",
        )
        return context

    def form_valid(self, form):
        try:
            services.manage_member(
                actor=self.request.user,
                member_id=self.kwargs["pk"],
                action=self.kwargs["action"],
                **form.cleaned_data,
            )
        except services.AccountActionError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(self.request, _("Member account updated."))
        return super().form_valid(form)
