from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views import View
from django.views.generic import ListView


class InboxView(LoginRequiredMixin, ListView):
    template_name = "notifications/inbox.html"
    extra_context = {"active_nav": "notifications"}
    context_object_name = "notifications"
    paginate_by = 20

    def get_queryset(self):
        return self.request.user.notifications.order_by("-created_at", "-pk")


class OpenNotificationView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        notifications = request.user.notifications
        notification = get_object_or_404(notifications.select_related("linked_rental"), pk=pk)
        notifications.filter(pk=notification.pk, read_at__isnull=True).update(read_at=timezone.now())

        rental = notification.linked_rental
        if rental and (rental.member_id == request.user.pk or request.user.is_staff):
            return redirect("rentals:detail", pk=rental.pk)
        if notification.linked_item_id:
            return redirect("items:detail", pk=notification.linked_item_id)
        return redirect("notifications:inbox")
