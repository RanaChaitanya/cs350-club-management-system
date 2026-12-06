from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import DetailView, TemplateView
from core import models
from core.models import Rental
from core.permissions import ManagerRequiredMixin
from core.photos import private_file_response
from rentals import forms, integrations
from returns.history import attach_rental_history

from . import services
from .forms import RentalRequestForm


def _prepare_rental_cards(rentals):
    attach_rental_history(rentals)
    for rental in rentals:
        rental.days_left = (
            services.days_until_due(rental.due_at)
            if rental.due_at and rental.status == models.RentalStatus.ON_LOAN
            else None
        )
        rental.days_overdue = (
            -rental.days_left if rental.days_left is not None and rental.days_left < 0 else None
        )
        rental.return_days_late = (
            services.days_late(rental.due_at, requested_at=rental.return_requested_at)
            if rental.status == models.RentalStatus.RETURN_REQUESTED
            and rental.due_at
            and rental.return_requested_at
            else None
        )


class MyRentalsView(LoginRequiredMixin, TemplateView):
    template_name = "rentals/my_rentals.html"
    extra_context = {"active_nav": "rentals"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        rentals = (
            Rental.objects.filter(member=self.request.user)
            .select_related("item")
            .order_by("-requested_at", "-pk")
        )

        active_rentals = list(
            rentals.filter(status__in=services.ACTIVE_STATUSES)
        )

        past_rentals = Paginator(
            rentals.exclude(status__in=services.ACTIVE_STATUSES),
            10,
        ).get_page(self.request.GET.get("page"))

        displayed = [
            *active_rentals,
            *past_rentals,
        ]

        _prepare_rental_cards(displayed)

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


class RentalDetailView(LoginRequiredMixin, DetailView):
    template_name = "rentals/detail.html"
    context_object_name = "rental"

    def get_queryset(self):
        rentals = Rental.objects.select_related("item", "member", "lost_settled_by")
        if self.request.user.is_staff:
            return rentals
        return rentals.filter(member=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        _prepare_rental_cards([self.object])
        show_manager_details = self.object.member_id != self.request.user.pk
        context.update(
            active_nav="manage" if show_manager_details else "rentals",
            show_manager_details=show_manager_details,
            rental_details_template="returns/rental_details.html",
        )
        return context


class RequestManagementView(ManagerRequiredMixin, TemplateView):
    template_name = "rentals/manage_requests.html"
    extra_context = {"active_nav": "manage"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tab = self.request.GET.get("tab")
        context["tab"] = "awaiting" if tab == "awaiting" else "pending"
        now = timezone.now()
        pending = Rental.objects.filter(status=models.RentalStatus.REQUESTED)
        awaiting = Rental.objects.filter(status=models.RentalStatus.APPROVED)

        if context["tab"] == "pending":
            groups = {}
            rentals = pending.select_related("item", "member").order_by("requested_at", "pk")
            for rental in rentals:
                group = groups.setdefault(rental.item_id, {"item": rental.item, "requests": []})
                rental.queue_position = len(group["requests"]) + 1
                rental.restriction = integrations.restriction_reason(rental.member, now=now)
                rental.approve_blocked_reason = rental.restriction
                if not rental.restriction and rental.item.status != models.ItemStatus.AVAILABLE:
                    rental.approve_blocked_reason = _(
                        "This item is %(status)s. "
                        "It cannot be approved until it is available again."
                    ) % {"status": rental.item.status}
                group["requests"].append(rental)
            context.update(
                pending_groups=list(groups.values()),
                pending_count=len(rentals),
                awaiting_count=awaiting.count(),
            )
        else:
            rentals = awaiting.select_related("item", "member", "approving_manager").order_by(
                "pickup_expires_at", "pk"
            )
            for rental in rentals:
                seconds_left = (
                    (rental.pickup_expires_at - now).total_seconds()
                    if rental.pickup_expires_at is not None
                    else None
                )
                minutes_left = 0 if seconds_left is None else max(0, int(seconds_left // 60))
                rental.pickup_hours_left, rental.pickup_minutes_left = divmod(minutes_left, 60)
                rental.pickup_overdue = seconds_left is not None and seconds_left <= 0
                rental.pickup_soon = seconds_left is not None and seconds_left < 24 * 3600
            context.update(
                awaiting_rentals=rentals,
                pending_count=pending.count(),
                awaiting_count=len(rentals),
            )
        return context

class HandoverView(ManagerRequiredMixin, DetailView):
    model = Rental
    template_name = "rentals/handover.html"
    context_object_name = "rental"
    extra_context = {"active_nav": "manage"}

    def get_queryset(self):
        return Rental.objects.select_related("item", "member", "approving_manager")

    def get_context_data(self, *, form=None, **kwargs):
        context = super().get_context_data(**kwargs)
        if form is None:
            form = forms.HandoverForm(parts=self.object.item.parts.order_by("name"))
        now = timezone.now()
        blocked_reason = services.handover_blocked_reason(
            self.object, item=self.object.item, now=now
        )
        context.update(
            form=form,
            parts=form.parts,
            can_hand_over=blocked_reason is None,
            blocked_reason=blocked_reason,
            default_due_at=services.compute_due_at(handed_over_at=now),
        )
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = forms.HandoverForm(
            request.POST, request.FILES, parts=self.object.item.parts.order_by("name")
        )
        if not form.is_valid():
            messages.error(
                request, _("Some fields need attention. Re-select the photos and try again.")
            )
            return self.render_to_response(self.get_context_data(form=form))

        try:
            rental = services.record_handover(
                rental_id=self.object.pk,
                manager=request.user,
                photos=form.cleaned_data["photos"],
                checklist=form.checklist(),
                rental_days=form.cleaned_data["rental_days"],
                note=form.cleaned_data["note"],
            )
        except services.RentalActionError as error:
            messages.error(request, error.message)
            self.object = self.get_queryset().filter(pk=self.object.pk).first() or self.object
            return self.render_to_response(self.get_context_data(form=form))

        messages.success(
            request,
            _("Handover recorded. %(item)s is due back on %(due)s.")
            % {
                "item": rental.item.name,
                "due": timezone.localtime(rental.due_at).strftime("%Y-%m-%d %H:%M"),
            },
        )
        return redirect(reverse("rentals:manage_requests") + "?tab=awaiting")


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
            rental = services.cancel_rental(
                rental_id=pk, member=request.user, expected_status=request.POST.get("expected_status")
            )
        except services.RentalActionError as error:
            messages.error(request, error.message)
        else:
            messages.success(
                request, _("Your request for %(item)s was cancelled.") % {"item": rental.item.name}
            )
        return redirect("rentals:my_rentals")


class ApproveRentalView(ManagerRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        item_id = Rental.objects.filter(pk=pk).values("item_id")[:1]
        competing_count = (
            Rental.objects.filter(item_id=item_id, status=models.RentalStatus.REQUESTED)
            .exclude(pk=pk)
            .count()
        )
        try:
            rental = services.approve_rental(rental_id=pk, manager=request.user)
        except services.RentalActionError as error:
            messages.error(request, error.message)
        else:
            member_and_item = {"member": rental.member.name, "item": rental.item.name}
            message = (
                _(
                    "Approved %(member)s's request for %(item)s. "
                    "Other requests for this item were rejected automatically."
                )
                if competing_count
                else _("Approved %(member)s's request for %(item)s.")
            )
            messages.success(request, message % member_and_item)
        return redirect(reverse("rentals:manage_requests") + "?tab=pending")


class RejectRentalView(ManagerRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        destination = reverse("rentals:manage_requests") + "?tab=pending"
        form = forms.RejectRequestForm(request.POST)
        if not form.is_valid():
            messages.error(
                request, _("Enter a reason for the rejection (up to 500 characters) and try again.")
            )
            return redirect(destination)

        try:
            rental = services.reject_rental(
                rental_id=pk, manager=request.user, reason=form.cleaned_data["reason"]
            )
        except services.RentalActionError as error:
            messages.error(request, error.message)
        else:
            messages.success(
                request,
                _("Rejected %(member)s's request for %(item)s.")
                % {"member": rental.member.name, "item": rental.item.name},
            )
        return redirect(destination)


class RevokeApprovalView(ManagerRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        destination = reverse("rentals:manage_requests") + "?tab=awaiting"
        form = forms.RevokeApprovalForm(request.POST)
        if not form.is_valid():
            messages.error(
                request, _("The reason is invalid. Enter up to 500 characters and try again.")
            )
            return redirect(destination)

        try:
            rental = services.revoke_approval(
                rental_id=pk, manager=request.user, reason=form.cleaned_data["reason"]
            )
        except services.RentalActionError as error:
            messages.error(request, error.message)
        else:
            messages.success(
                request,
                _("Revoked %(member)s's approval for %(item)s.")
                % {"member": rental.member.name, "item": rental.item.name},
            )
        return redirect(destination)


class RentalPhotoView(LoginRequiredMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        photo = get_object_or_404(
            models.Photo.objects.filter(rental__isnull=False,purged_at__isnull=True,).select_related("rental"),
            pk=pk,
        )
        if (not request.user.is_staff and photo.rental.member_id != request.user.pk):
            raise Http404
        return private_file_response(photo.image, thumbnail=request.GET.get("size") == "thumbnail")
