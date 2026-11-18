from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import DetailView, TemplateView
from core.models import Rental
from core.permissions import ManagerRequiredMixin, MemberRequiredMixin

class ReturnRequestView(MemberRequiredMixin, DetailView):
    model = Rental
    template_name = "returns/request.html"
    context_object_name = "rental"
    extra_context = {"active_nav": "rentals"}

    def get_queryset(self):
        return Rental.objects.filter(
            member=self.request.user
        )

class CheckInView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/check_in.html"
    extra_context = {"active_nav": "manage"}

class OverdueView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/overdue.html"
    extra_context = {"active_nav": "manage"}

class RentalHistoryView(ManagerRequiredMixin, TemplateView):
    template_name = "returns/history.html"
    extra_context = {"active_nav": "manage"}