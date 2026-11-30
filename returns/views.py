
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView
from django.utils import timezone
from rentals.services import days_late

from core.models import ItemStatus, Rental, RentalStatus, PhotoKind
from core.permissions import ManagerRequiredMixin

from . import services
from .forms import CancelReturnRequestForm, ReturnRequestForm, CheckInForm, RejectReturnForm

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

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        rentals = Rental.objects.select_related("item", "member",)

        context["pending_returns"] = rentals.filter(
            status=RentalStatus.RETURN_REQUESTED,
        ).order_by("return_expires_at", "pk")

        context["direct_returns"] = rentals.filter(
            status=RentalStatus.ON_LOAN,
        ).order_by("due_at", "pk")

        context["now"] = timezone.now()
        return context

class OverdueView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/overdue.html"
    extra_context = {"active_nav": "manage"}

class RentalHistoryView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/history.html"
    extra_context = {"active_nav": "manage"}


class CheckInDetailView(ManagerRequiredMixin, View):
    template_name = "returns/check_in_detail.html"

    def get_rental(self, pk):
        return get_object_or_404(
            Rental.objects.select_related("item", "member"),
            pk=pk,
        )

    def render_form(self, request, rental, form):
        photos = rental.photos.filter(purged_at__isnull=True,).order_by("uploaded_at")
        return_photos = photos.none()

        if (rental.status == RentalStatus.RETURN_REQUESTED and rental.return_requested_at):
            return_photos = photos.filter(
                kind=PhotoKind.RETURN_REQUEST,
                uploaded_at__gte=rental.return_requested_at,
            )

        reference_time = (
            rental.return_requested_at
            if rental.status == RentalStatus.RETURN_REQUESTED
            else timezone.now()
        )

        late_days = None

        if rental.due_at and reference_time:
            late_days = days_late(rental.due_at, requested_at=reference_time,)

        return render(request, self.template_name, {
                "rental": rental,
                "form": form,
                "handover_photos": photos.filter(kind=PhotoKind.HANDOVER,),
                "return_photos": return_photos,
                "late_days": late_days,
                "direct_return": (rental.status == RentalStatus.ON_LOAN),
                "active_nav": "manage",
            },
        )

    def get(self, request, pk):
        rental = self.get_rental(pk)
        blocked_reason = services.check_in_blocked_reason(rental)

        if blocked_reason:
            messages.error(request, blocked_reason)
            return redirect("returns:check_in")

        form = CheckInForm(parts=services.get_check_in_parts(rental), initial={"version": rental.version},)
        return self.render_form(request, rental, form)

    def post(self, request, pk):
        rental = self.get_rental(pk)
        form = CheckInForm(request.POST, request.FILES, parts=services.get_check_in_parts(rental),)

        if form.is_valid():
            try:
                services.record_check_in(
                    rental_id=rental.pk,
                    manager=request.user,
                    expected_version=form.cleaned_data["version"],
                    photos=form.cleaned_data["photos"],
                    checklist=form.checklist(),
                    result=form.cleaned_data["result"],
                    note=form.cleaned_data["note"],
                )
            except services.ReturnActionError as error:
                form.add_error(None, str(error))
                rental.refresh_from_db()
            else:
                messages.success(request, "Check-in completed successfully.",)
                return redirect("returns:check_in")

        return self.render_form(request, rental, form)


class RejectReturnRequestView(ManagerRequiredMixin, View):
    template_name = "returns/reject_request.html"

    def get_rental(self, pk):
        return get_object_or_404(Rental.objects.select_related("item", "member"), pk=pk,)

    def render_form(self, request, rental, form):
        return render(
            request,
            self.template_name,
            {
                "rental": rental,
                "form": form,
                "active_nav": "manage",
            },
        )

    def get(self, request, pk):
        rental = self.get_rental(pk)

        if rental.status != RentalStatus.RETURN_REQUESTED:
            messages.error(request, f"Current rental status: {rental.status}.",)
            return redirect("returns:check_in")

        if services.check_in_blocked_reason(rental):
            messages.error(request, services.check_in_blocked_reason(rental),)
            return redirect("returns:check_in")

        form = RejectReturnForm(initial={"version": rental.version})
        return self.render_form(request, rental, form)

    def post(self, request, pk):
        rental = self.get_rental(pk)
        form = RejectReturnForm(request.POST)

        if form.is_valid():
            try:
                services.reject_return_request(
                    rental_id=rental.pk,
                    manager=request.user,
                    expected_version=form.cleaned_data["version"],
                    reason=form.cleaned_data["reason"],
                )
            except services.ReturnActionError as error:
                form.add_error(None, str(error))
                rental.refresh_from_db()
            else:
                messages.success(request,"Return request rejected successfully.",)
                return redirect("returns:check_in")
        return self.render_form(request, rental, form)