
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView

from core.models import ItemStatus, Rental, RentalStatus
from core.permissions import ManagerRequiredMixin

from . import services
from .forms import CancelReturnRequestForm, ReturnRequestForm

class ReturnRequestView(LoginRequiredMixin, View):
    template_name = "returns/request.html"

    def get_rental(self, request, pk):
        return get_object_or_404(
            Rental.objects.select_related("item"),
            pk=pk,
            member=request.user,
        )

    def render_form(self, request, rental, form):
        return render(
            request,
            self.template_name,
            {
                "rental": rental,
                "form": form,
                "active_nav": "rentals",
            },
        )

    def get(self, request, pk):
        rental = self.get_rental(request, pk)

        if (
            rental.status != RentalStatus.ON_LOAN
            or rental.item.status != ItemStatus.ON_LOAN
        ):
            messages.error(
                request,
                f"This rental cannot be returned. "
                f"Current status: {rental.status}.",
            )
            return redirect("rentals:my_rentals")

        form = ReturnRequestForm(
            initial={"version": rental.version}
        )

        return self.render_form(request, rental, form)

    def post(self, request, pk):
        rental = self.get_rental(request, pk)

        form = ReturnRequestForm(request.POST, request.FILES,)

        if form.is_valid():
            try:
                services.request_return(
                    rental_id=rental.pk,
                    member=request.user,
                    expected_version=form.cleaned_data["version"],
                    condition_note=form.cleaned_data["condition_note"],
                    photos=form.cleaned_data["photos"],
                )
            except services.ReturnActionError as error:
                form.add_error(None, str(error))
            else:
                messages.success(
                    request,
                    "Return request submitted successfully.",
                )
                return redirect("rentals:my_rentals")

        return self.render_form(request, rental, form)


class CancelReturnRequestView(LoginRequiredMixin, View):
    def post(self, request, pk):
        rental = get_object_or_404(
            Rental,
            pk=pk,
            member=request.user,
        )

        form = CancelReturnRequestForm(request.POST)

        if not form.is_valid():
            messages.error(
                request,
                "Invalid request. Refresh My Rentals and try again.",
            )
            return redirect("rentals:my_rentals")

        try:
            services.cancel_return_request(
                rental_id=rental.pk,
                member=request.user,
                expected_version=form.cleaned_data["version"],
            )
        except services.ReturnActionError as error:
            messages.error(request, str(error))
        else:
            messages.success(
                request,
                "Return request cancelled successfully.",
            )

        return redirect("rentals:my_rentals")

class CheckInView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/check_in.html"
    extra_context = {"active_nav": "manage"}

class OverdueView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/overdue.html"
    extra_context = {"active_nav": "manage"}

class RentalHistoryView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/history.html"
    extra_context = {"active_nav": "manage"}