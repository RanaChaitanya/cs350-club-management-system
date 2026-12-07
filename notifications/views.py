from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import ListView

from core.models import RentalStatus
from core.permissions import user_is_manager
from rentals.integrations import NotificationType


def _is_pending_request(notification):
    return (
        notification.type == NotificationType.RENTAL_REQUESTED
        and notification.linked_rental is not None
        and notification.linked_rental.status == RentalStatus.REQUESTED
    )


class InboxView(LoginRequiredMixin, ListView):
    template_name = "notifications/inbox.html"
    extra_context = {"active_nav": "notifications"}
    context_object_name = "notifications"
    paginate_by = 20

    def get_queryset(self):
        return self.request.user.notifications.select_related("linked_rental").order_by(
            "-created_at", "-pk"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if user_is_manager(self.request.user):
            for notification in context["notifications"]:
                notification.can_review_request = _is_pending_request(notification)
        return context


class MarkAllReadView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        unread = request.user.notifications.filter(read_at__isnull=True)
        if unread.update(read_at=timezone.now()):
            messages.success(request, _("All notifications marked as read."))
        return redirect("notifications:inbox")


class OpenNotificationView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        notifications = request.user.notifications
        notification = get_object_or_404(notifications.select_related("linked_rental"), pk=pk)
        notifications.filter(pk=notification.pk, read_at__isnull=True).update(read_at=timezone.now())

        rental = notification.linked_rental
        is_manager = user_is_manager(request.user)
        if is_manager and _is_pending_request(notification):
            review_url = reverse(
                "rentals:manage_requests",
                query={"tab": "pending"},
                fragment=f"rental-request-{rental.pk}",
            )
            return redirect(review_url)
        if rental and (rental.member_id == request.user.pk or is_manager):
            return redirect("rentals:detail", pk=rental.pk)
        if notification.linked_item_id:
            return redirect("items:detail", pk=notification.linked_item_id)
        return redirect("notifications:inbox")
