from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.views import View
from django.views.generic import TemplateView

from core.models import Item, Photo
from core.models.choices import ItemStatus, PhotoKind
from core.permissions import ManagerRequiredMixin, user_is_manager
from core.photos import private_file_response

from .selectors import build_item_history, due_date_for, filter_items, item_types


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


class ItemDetailView(LoginRequiredMixin, TemplateView):
    """SCR-03 Item Detail with role-based privacy rules (FR-ITM-03, FR-HIS-02, FR-HIS-04)."""

    template_name = "items/detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        registration_photos_qs = Photo.objects.filter(
            kind=PhotoKind.REGISTRATION,
            purged_at__isnull=True,
        ).order_by("uploaded_at", "pk")

        item = get_object_or_404(
            Item.objects.prefetch_related(
                "parts",
                Prefetch("photos", queryset=registration_photos_qs, to_attr="registration_photos"),
            ),
            pk=self.kwargs["pk"],
        )

        is_manager = user_is_manager(self.request.user)
        
        context.update(
            {
                "active_nav": "items",
                "item": item,
                "photos": item.registration_photos,
                "parts": item.parts.all(),
                "due_date": due_date_for(item),
                "is_available": item.status == ItemStatus.AVAILABLE,
                "is_on_loan": item.status == ItemStatus.ON_LOAN,
                "is_manager": is_manager,
                "history": build_item_history(item) if is_manager else [],
            }
        )
        return context



class ItemManageView(ManagerRequiredMixin, TemplateView):
    template_name = "items/manage.html"
    extra_context = {"active_nav": "manage"}
