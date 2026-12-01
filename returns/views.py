
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView
from django.utils import timezone
from rentals.services import days_late
from django.db.models import Prefetch
from django.core.paginator import Paginator

from core.models import Item, ItemStatus, Rental, RentalStatus, PhotoKind, Warning
from core.permissions import ManagerRequiredMixin

from . import services
from .forms import CancelReturnRequestForm, ReturnRequestForm, CheckInForm, RejectReturnForm, WarningForm, MarkLostForm, LostSettlementForm, RentalHistoryFilterForm
from .history import (
    attach_rental_history,
    search_rental_history,
    get_item_statistics,
)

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

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()

        warning_prefetch = Prefetch(
            "warnings",
            queryset=Warning.objects.select_related("issued_by").order_by("-issued_at", "-pk"),
        )

        overdue = list(
            services.get_overdue_rentals(now=now)
            .prefetch_related(warning_prefetch)
        )

        for rental in overdue:
            rental.days_overdue = services.overdue_days(rental, now=now,)

            rental.long_term = services.is_long_term_overdue(rental, now=now,)

        lost = list(
            services.get_unsettled_lost_rentals()
            .prefetch_related(warning_prefetch)
        )

        context["overdue_rentals"] = overdue
        context["lost_rentals"] = lost
        context["overdue_count"] = len(overdue)
        context["long_term_count"] = sum(rental.long_term for rental in overdue)
        context["lost_count"] = len(lost)

        return context


class RentalHistoryView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/history.html"
    extra_context = {"active_nav": "manage"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = RentalHistoryFilterForm(self.request.GET)
        rentals = Rental.objects.none()
        statistics = Item.objects.none()

        if form.is_valid():
            filters = form.cleaned_data
            rentals = search_rental_history(**filters,)

            statistics = get_item_statistics(
                start_date=filters["start_date"],
                end_date=filters["end_date"],
                item=filters["item"],
            )

        rental_page = Paginator(rentals, 10,).get_page(self.request.GET.get("page"))
        statistics_page = Paginator(statistics, 20,).get_page(self.request.GET.get("stats_page"))
        attach_rental_history(rental_page)

        for item in statistics_page:
            item.overdue_rate = (round(item.overdue_count / item.rental_count * 100, 1,)
                if item.rental_count
                else 0
            )

        context.update(
            filter_form=form,
            rental_page=rental_page,
            statistics_page=statistics_page,
        )

        return context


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


class OverdueActionView(ManagerRequiredMixin, View):
    template_name = "returns/overdue_action.html"
    action = None

    configurations = {
        "warning": {
            "form": WarningForm,
            "title": "Record Warning",
            "button": "Record Warning",
            "confirmation": "Save this warning record?",
            "danger": False,
        },
        "lost": {
            "form": MarkLostForm,
            "title": "Mark Item Lost",
            "button": "Mark Lost",
            "confirmation": (
                "The rental will be closed as Lost and the item will become Unavailable. The member will remain restricted."
            ),
            "danger": True,
        },
        "settlement": {
            "form": LostSettlementForm,
            "title": "Settle Lost Rental",
            "button": "Lift Restriction",
            "confirmation": (
                "This will lift the restriction caused by this lost rental. Other restrictions will remain active."
            ),
            "danger": False,
        },
    }

    def get_rental(self, pk):
        return get_object_or_404(
            Rental.objects.select_related("item", "member",),
            pk=pk,
        )

    def blocked_reason(self, rental):
        if self.action == "settlement":
            if rental.status != RentalStatus.LOST:
                return "This rental is not Lost."

            if rental.lost_settled_at is not None:
                return "This rental has already been settled."

            return None

        if services.overdue_days(rental) == 0:
            return "This rental is not overdue."

        if rental.item.status != ItemStatus.ON_LOAN:
            return "This item is not currently On Loan."

        if (self.action == "lost" and not services.is_long_term_overdue(rental)):
            return (
                "This rental must be at least seven days overdue."
            )

        return None

    def render_form(self, request, rental, form):
        config = self.configurations[self.action]

        return render(
            request,
            self.template_name,
            {
                "rental": rental,
                "form": form,
                "page_title": config["title"],
                "button_label": config["button"],
                "confirmation": config["confirmation"],
                "danger": config["danger"],
                "action": self.action,
                "days_overdue": services.overdue_days(rental),
                "active_nav": "manage",
            },
        )

    def get(self, request, pk):
        rental = self.get_rental(pk)

        blocked = self.blocked_reason(rental)

        if blocked:
            messages.error(request, blocked)
            return redirect("returns:overdue")

        form_class = self.configurations[self.action]["form"]

        form = form_class(
            initial={"version": rental.version}
        )

        return self.render_form(request, rental, form)

    def post(self, request, pk):
        rental = self.get_rental(pk)
        form_class = self.configurations[self.action]["form"]
        form = form_class(request.POST)

        if form.is_valid():
            data = form.cleaned_data

            arguments = {
                "rental_id": rental.pk,
                "manager": request.user,
                "expected_version": data["version"],
            }

            try:
                if self.action == "warning":
                    services.record_warning(**arguments, channel=data["channel"], note=data["note"],)
                    success = "Warning recorded successfully."
                elif self.action == "lost":
                    services.mark_lost(**arguments, reason=data["reason"],)
                    success = "Item marked lost successfully."
                else:
                    services.settle_lost_rental(**arguments, note=data["note"],)
                    success = ("Lost rental settled successfully. Its restriction has been lifted.")
            except services.ReturnActionError as error:
                form.add_error(None, str(error))
                rental.refresh_from_db()
            else:
                messages.success(request, success)
                return redirect("returns:overdue")

        return self.render_form(request, rental, form)