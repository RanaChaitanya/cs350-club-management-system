from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import DetailView, TemplateView
from core.models import Rental
from core.permissions import ManagerRequiredMixin, MemberRequiredMixin

class MyRentalsView(MemberRequiredMixin, TemplateView):
    template_name = "rentals/my_rentals.html"
    extra_context = {"active_nav": "rentals"}

class RequestManagementView(ManagerRequiredMixin, TemplateView):
    template_name = "rentals/manage_requests.html"
    extra_context = {"active_nav": "manage"}

class HandoverView(ManagerRequiredMixin, DetailView):
    model = Rental
    template_name = "rentals/handover.html"
    context_object_name = "rental"
    extra_context = {"active_nav": "manage"}