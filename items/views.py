from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import DetailView, TemplateView
from core.models import Item
from core.permissions import ManagerRequiredMixin

class ItemListView(LoginRequiredMixin, TemplateView):
    template_name = "items/list.html"
    extra_context = {"active_nav": "items"}

class ItemDetailView(LoginRequiredMixin, DetailView):
    model = Item
    template_name = "items/detail.html"
    context_object_name = "item"
    extra_context = {"active_nav": "items"}

class ItemManageView(ManagerRequiredMixin, TemplateView):
    template_name = "items/manage.html"
    extra_context = {"active_nav": "manage"}