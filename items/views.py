import segno
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View
from django.views.generic import TemplateView

from core.models import Item, Photo, Rental
from core.models.choices import ItemStatus, PhotoKind, RentalStatus
from core.permissions import ManagerRequiredMixin, user_is_manager
from core.photos import private_file_response
from returns.services import is_long_term_overdue

from .forms import ItemCreateForm, ItemEditForm, ItemPartFormSet
from .selectors import build_item_history, due_date_for, filter_items, item_types
from .services import (
    ItemActionError,
    has_active_rental,
    mark_available,
    mark_unavailable,
    register_item,
    update_item,
)


class ItemPhotoView(LoginRequiredMixin, View):
    """Serve non-purged item registration photos only to logged-in users (NFR-SEC-04)."""

    http_method_names = ["get"]

    def get(self, request, pk: int):
        photo = get_object_or_404(
            Photo.objects.filter(item__isnull=False, purged_at__isnull=True),
            pk=pk,
        )
        return private_file_response(photo.image, thumbnail=request.GET.get("size") == "thumbnail")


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
<<<<<<< HEAD
        active_rental = None
        if item.status == ItemStatus.AWAITING_HANDOVER:
            active_rental = item.rentals.filter(status=RentalStatus.APPROVED).first()
        elif item.status == ItemStatus.ON_LOAN:
            active_rental = item.rentals.filter(status=RentalStatus.ON_LOAN).first()
        elif item.status == ItemStatus.AWAITING_CHECKIN:
            active_rental = item.rentals.filter(status=RentalStatus.RETURN_REQUESTED).first()

=======
        history = None
        if is_manager:
            entries = list(reversed(build_item_history(item)))
            history = Paginator(entries, 25).get_page(self.request.GET.get("history_page"))
>>>>>>> 9c8ccb763799d533658591226e447155b2d20758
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
<<<<<<< HEAD
                "active_rental": active_rental,
                "history": build_item_history(item) if is_manager else [],
=======
                "history": history,
>>>>>>> 9c8ccb763799d533658591226e447155b2d20758
            }
        )
        return context


class ItemManageView(ManagerRequiredMixin, TemplateView):
    """SCR-11 Item Management list view."""

    template_name = "items/manage.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page_obj = filter_items(self.request.GET, per_page=25)
        selected_status = (self.request.GET.get("status") or "").strip()
        if selected_status not in ItemStatus.values:
            selected_status = ""

        context.update(
            {
                "active_nav": "manage",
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


class ItemCreateView(ManagerRequiredMixin, View):
    """SCR-11 Register a new item (FR-ITM-01, FR-ITM-02)."""

    template_name = "items/form.html"

    def _build_context(self, form, formset):
        return {
            "active_nav": "manage",
            "is_edit": False,
            "form": form,
            "formset": formset,
            "types": item_types(),
            "parts_locked": False,
        }

    def get(self, request):
        form = ItemCreateForm()
        formset = ItemPartFormSet(prefix="parts")
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = ItemCreateForm(request.POST, request.FILES)
        formset = ItemPartFormSet(request.POST, prefix="parts")

        if form.is_valid() and formset.is_valid():
            try:
                item = register_item(
                    manager=request.user,
                    name=form.cleaned_data["name"],
                    type=form.cleaned_data["type"],
                    storage_location=form.cleaned_data["storage_location"],
                    condition_note=form.cleaned_data["condition_note"],
                    parts=formset.to_dicts(),
                    photos=form.cleaned_data["photos"],
                    number_prefix=form.cleaned_data["number_prefix"],
                )
            except ItemActionError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(
                    request,
                    _("Registered %(name)s as %(number)s.")
                    % {"name": item.name, "number": item.unique_number},
                )
                return redirect("items:detail", pk=item.pk)

        messages.error(
            request,
            _("Some fields need attention. Re-select the photos and try again."),
        )
        return render(request, self.template_name, self._build_context(form, formset))


class ItemEditView(ManagerRequiredMixin, View):
    """SCR-11 Edit item details, parts, photos, and status (FR-ITM-04, FR-ITM-05)."""

    template_name = "items/form.html"

    def _get_item(self, pk: int) -> Item:
        return get_object_or_404(Item.objects.prefetch_related("parts"), pk=pk)

    def _build_context(self, item, form, formset):
        existing_photos = Photo.objects.filter(
            item=item,
            kind=PhotoKind.REGISTRATION,
            purged_at__isnull=True,
        ).order_by("uploaded_at", "pk")
        lost_rental_pk = None
        if item.status == ItemStatus.ON_LOAN:
            rental = item.rentals.filter(
                status=RentalStatus.ON_LOAN,
                return_requested_at__isnull=True,
            ).first()
            if rental is not None and is_long_term_overdue(rental):
                lost_rental_pk = rental.pk

        return {
            "active_nav": "manage",
            "is_edit": True,
            "item": item,
            "form": form,
            "formset": formset,
            "types": item_types(),
            "parts_locked": has_active_rental(item),
            "existing_photos": existing_photos,
            "lost_rental_pk": lost_rental_pk,
        }

    def get(self, request, pk: int):
        item = self._get_item(pk)
        form = ItemEditForm(instance=item)
        formset = ItemPartFormSet(instance=item, prefix="parts")
        return render(request, self.template_name, self._build_context(item, form, formset))

    def post(self, request, pk: int):
        item = self._get_item(pk)
        parts_locked = has_active_rental(item)
        form = ItemEditForm(request.POST, request.FILES, instance=item)
        formset = ItemPartFormSet(request.POST, instance=item, prefix="parts")

        if parts_locked:
            parts_payload = [
                {"name": part.name, "quantity": part.quantity} for part in item.parts.all()
            ]
            formset_ok = True
        else:
            formset_ok = formset.is_valid()
            parts_payload = formset.to_dicts() if formset_ok else []

        if form.is_valid() and formset_ok:
            try:
                remove_ids = [photo.pk for photo in form.cleaned_data["remove_photos"]]
                update_item(
                    item_id=item.pk,
                    manager=request.user,
                    name=form.cleaned_data["name"],
                    type=form.cleaned_data["type"],
                    storage_location=form.cleaned_data["storage_location"],
                    condition_note=form.cleaned_data["condition_note"],
                    parts=parts_payload,
                    new_photos=form.cleaned_data["new_photos"],
                    remove_photo_ids=remove_ids,
                )
            except ItemActionError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(request, _("Item details updated."))
                return redirect("items:detail", pk=item.pk)

        messages.error(
            request,
            _("Some fields need attention. Re-select the photos and try again."),
        )
        return render(request, self.template_name, self._build_context(item, form, formset))


class MarkUnavailableView(ManagerRequiredMixin, View):
    """POST-only endpoint to mark an Available item Unavailable (FR-ITM-05)."""

    http_method_names = ["post"]

    def post(self, request, pk: int):
        try:
            item = mark_unavailable(
                item_id=pk,
                manager=request.user,
                reason=request.POST.get("reason", ""),
                expected_status=request.POST.get("expected_status", ""),
            )
        except ItemActionError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(
                request,
                _("%(number)s marked Unavailable.")
                % {"number": item.unique_number},
            )
            pending_count = Rental.objects.filter(
                item=item, status=RentalStatus.REQUESTED
            ).count()
            if pending_count > 0:
                messages.info(
                    request,
                    ngettext(
                        "%(count)d pending request exists for this item. "
                        "Reject it in Request Management.",
                        "%(count)d pending requests exist for this item. "
                        "Reject them in Request Management.",
                        pending_count,
                    )
                    % {"count": pending_count},
                )
        return redirect("items:edit", pk=pk)


class MarkAvailableView(ManagerRequiredMixin, View):
    """POST-only endpoint to return an Unavailable item to Available (FR-ITM-05)."""

    http_method_names = ["post"]

    def post(self, request, pk: int):
        try:
            item = mark_available(
                item_id=pk,
                manager=request.user,
                expected_status=request.POST.get("expected_status", ""),
                note=request.POST.get("note", ""),
            )
        except ItemActionError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(
                request,
                _("%(number)s returned to Available.") % {"number": item.unique_number},
            )
        return redirect("items:edit", pk=pk)


class ItemLabelView(ManagerRequiredMixin, TemplateView):
    """Printable QR label for one item (FR-EXT-02)."""

    template_name = "items/label.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item = get_object_or_404(Item, pk=self.kwargs["pk"])
        detail_url = self.request.build_absolute_uri(
            reverse("items:detail", args=[item.pk])
        )
        context.update(
            {
                "active_nav": "manage",
                "item": item,
                "detail_url": detail_url,
                "qr_svg": segno.make(detail_url, error="m").svg_inline(),
            }
        )
        return context
