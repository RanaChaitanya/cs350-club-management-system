from django.contrib import messages
from django.contrib.auth import login
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import TemplateView

from core.forms import ClubSetupForm
from core.models import Club
from core.permissions import ManagerRequiredMixin
from core.services import SetupError, setup_club


def home(request):
    return redirect("items:list")


class ManageView(ManagerRequiredMixin, TemplateView):
    template_name = "core/manage.html"
    extra_context = {"active_nav": "manage"}


class SetupView(View):
    """One-time website setup: name the club and create its first manager."""

    template_name = "core/setup.html"

    def dispatch(self, request, *args, **kwargs):
        if Club.load() is not None:
            if request.user.is_authenticated:
                return redirect("items:list")
            return redirect("accounts:login")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, {"form": ClubSetupForm()})

    def post(self, request):
        form = ClubSetupForm(request.POST)
        if form.is_valid():
            try:
                club, manager = setup_club(
                    club_name=form.cleaned_data["club_name"],
                    user_id=form.cleaned_data["user_id"],
                    name=form.cleaned_data["name"],
                    password=form.cleaned_data["password1"],
                    contact_number=form.cleaned_data["contact_number"],
                )
            except SetupError as exc:
                form.add_error(None, exc.message)
            else:
                login(request, manager)
                messages.success(
                    request,
                    _("%(club)s is ready. You are signed in as its manager.")
                    % {"club": club.name},
                )
                return redirect("items:list")

        return render(request, self.template_name, {"form": form})
