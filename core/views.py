from django.shortcuts import redirect
from django.views.generic import TemplateView
from core.permissions import ManagerRequiredMixin

def home(request):
    return redirect("items:list")

class ManageView(ManagerRequiredMixin, TemplateView):
    template_name = "core/manage.html"
    extra_context = {"active_nav": "manage"}