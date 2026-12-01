from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.views import View
from django.views.generic import TemplateView, DetailView

from core.models import Item, Photo
from core.models.choices import ItemStatus
from core.permissions import ManagerRequiredMixin
from core.photos import private_file_response

from .selectors import filter_items, item_types


class ItemPhotoView(LoginRequiredMixin, View):
    """Serve non-purged item registration photos only to logged-in users (NFR-SEC-04)."""

    http_method_names = ["get"]

    def get(self, request, pk: int):
        photo = get_object_or_404(
            Photo.objects.filter(item__isnull=False, purged_at__isnull=True),
            pk=pk,
        )
        return private_file_response(photo.image)


class ItemListView(LoginRequiredMixin, TemplateView):
    """SCR-02 Item List with live HTMX search/filter and no-JS GET fallback."""

    template_name = "items/list.html"
    partial_template_name = "items/includes/results.html"

    def get_template_names(self):
        if getattr(self.request, "htmx", False):
            return [self.partial_template_name]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page_obj = filter_items(self.request.GET, per_page=20)
        selected_status = (self.request.GET.get("status") or "").strip()
        if selected_status not in ItemStatus.values:
            selected_status = ""

        context.update(
            {
                "active_nav": "items",
                "page_obj": page_obj,
                "items": page_obj.object_list,
                "types": item_types(),
                "status_choices": ItemStatus.choices,
                "q": (self.request.GET.get("q") or "").strip(),
                "selected_type": (self.request.GET.get("type") or "").strip(),
                "selected_status": selected_status,
            }
        )
        return context


class ItemDetailView(LoginRequiredMixin, DetailView):
    model = Item
    template_name = "items/detail.html"
    context_object_name = "item"
    extra_context = {"active_nav": "items"}


class ItemManageView(ManagerRequiredMixin, TemplateView):
    template_name = "items/manage.html"
    extra_context = {"active_nav": "manage"}
