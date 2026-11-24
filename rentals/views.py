from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import DetailView, TemplateView
from core import models
from core.models import Rental
from core.permissions import ManagerRequiredMixin

from . import services
from .forms import RentalRequestForm


class MyRentalsView(LoginRequiredMixin, TemplateView):
    template_name = "rentals/my_rentals.html"
    extra_context = {"active_nav": "rentals"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        rentals = (
            Rental.objects.filter(member=self.request.user)
            .select_related("item")
            .order_by("-requested_at")
        )
        active_rentals = []
        past_rentals = []
        for rental in rentals:
            rental.days_left = (
                services.days_until_due(rental.due_at)
                if rental.due_at and rental.status == models.RentalStatus.ON_LOAN
                else None
            )
            rental.days_overdue = (
                -rental.days_left if rental.days_left is not None and rental.days_left < 0 else None
            )
            if rental.status in services.ACTIVE_STATUSES:
                active_rentals.append(rental)
            else:
                past_rentals.append(rental)

        details_template = "returns/rental_details.html"
        try:
            get_template(details_template)
        except TemplateDoesNotExist:
            details_template = None

        context.update(
            active_rentals=active_rentals,
            past_rentals=past_rentals,
            rental_details_template=details_template,
        )
        return context

class RequestManagementView(ManagerRequiredMixin, TemplateView):
    template_name = "rentals/manage_requests.html"
    extra_context = {"active_nav": "manage"}

class HandoverView(ManagerRequiredMixin, DetailView):
    model = Rental
    template_name = "rentals/handover.html"
    context_object_name = "rental"
    extra_context = {"active_nav": "manage"}


class RequestRentalView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, item_id):
        item = get_object_or_404(models.Item, pk=item_id)
        form = RentalRequestForm(request.POST)
        if not form.is_valid():
            messages.error(
                request,
                _("The purpose note can be at most 500 characters. Shorten it and try again."),
            )
            return redirect("items:detail", pk=item.pk)

        try:
            services.request_rental(
                member=request.user, item_id=item.pk, purpose_note=form.cleaned_data["purpose_note"]
            )
        except services.RentalActionError as error:
            messages.error(request, error.message)
            return redirect("items:detail", pk=item.pk)

        messages.success(
            request,
            _("Your request for %(item)s was sent. A manager will review it.")
            % {"item": item.name},
        )
        return redirect("rentals:my_rentals")


class CancelRentalView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        try:
            rental = services.cancel_rental(rental_id=pk, member=request.user)
        except services.RentalActionError as error:
            messages.error(request, error.message)
        else:
            messages.success(
                request, _("Your request for %(item)s was cancelled.") % {"item": rental.item.name}
            )
        return redirect("rentals:my_rentals")