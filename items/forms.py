import re

from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils.translation import gettext_lazy as _

from core.models import Item, ItemPart, Photo
from core.models.choices import PhotoKind
from core.photos import PhotosField

PREFIX_RE = re.compile(r"^[A-Z0-9]{2,6}$")


class ItemBaseForm(forms.ModelForm):
    """Shared fields for item registration and editing."""

    class Meta:
        model = Item
        fields = ["name", "type", "storage_location", "condition_note"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "type": forms.TextInput(attrs={"class": "form-control", "list": "item-type-list"}),
            "storage_location": forms.TextInput(attrs={"class": "form-control"}),
            "condition_note": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def clean_name(self) -> str:
        value = (self.cleaned_data.get("name") or "").strip()
        if not value:
            raise ValidationError(_("Item name is required."))
        return value

    def clean_type(self) -> str:
        value = (self.cleaned_data.get("type") or "").strip()
        if not value:
            raise ValidationError(_("Item type is required."))
        return value

    def clean_storage_location(self) -> str:
        return (self.cleaned_data.get("storage_location") or "").strip()

    def clean_condition_note(self) -> str:
        return (self.cleaned_data.get("condition_note") or "").strip()


class ItemCreateForm(ItemBaseForm):
    """Registration form including optional number_prefix and 1-5 registration photos."""

    number_prefix = forms.CharField(
        required=False,
        max_length=6,
        label=_("Number prefix"),
        help_text=_(
            "Letters and digits, 2 to 6, for example CAM. Leave empty to derive it from the type."
        ),
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "CAM"}),
    )
    photos = PhotosField(min_count=1, label=_("Registration photos"))

    field_order = [
        "name",
        "type",
        "number_prefix",
        "storage_location",
        "condition_note",
        "photos",
    ]

    def clean_number_prefix(self) -> str:
        value = (self.cleaned_data.get("number_prefix") or "").strip().upper()
        if value and not PREFIX_RE.match(value):
            raise ValidationError(_("Use 2 to 6 letters or digits, for example CAM."))
        return value


class ItemEditForm(ItemBaseForm):
    """Edit form allowing photo additions/removals while keeping 1-5 active photos."""

    new_photos = PhotosField(min_count=0, required=False, label=_("Add photos"))
    remove_photos = forms.ModelMultipleChoiceField(
        queryset=Photo.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=_("Remove existing photos"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["remove_photos"].queryset = Photo.objects.filter(
            item=self.instance,
            kind=PhotoKind.REGISTRATION,
            purged_at__isnull=True,
        ).order_by("uploaded_at", "pk")

    def clean(self):
        cleaned = super().clean()
        existing_qs = self.fields["remove_photos"].queryset
        removed = cleaned.get("remove_photos") or []
        added = cleaned.get("new_photos") or []
        remaining_count = existing_qs.count() - len(removed)
        total = remaining_count + len(added)
        if total < 1 or total > 5:
            raise ValidationError(
                _("An item must have between 1 and 5 registration photos (currently %(total)s).")
                % {"total": total}
            )
        return cleaned


class ItemPartForm(forms.ModelForm):
    class Meta:
        model = ItemPart
        fields = ["name", "quantity"]
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": _("Part name")}
            ),
            "quantity": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": 1,
                    "max": 999,
                    "placeholder": _("No. of parts"),
                    "aria-label": _("No. of parts"),
                    "title": _("No. of parts"),
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial.setdefault("quantity", 1)

    def clean_name(self) -> str:
        value = (self.cleaned_data.get("name") or "").strip()
        if not value:
            raise ValidationError(_("Part name is required."))
        return value

    def clean_quantity(self) -> int:
        qty = self.cleaned_data.get("quantity")
        if qty is None or qty < 1 or qty > 999:
            raise ValidationError(_("Quantity must be between 1 and 999."))
        return qty


class BaseItemPartFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        seen = set()
        active_rows = 0
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or not form.cleaned_data:
                continue
            if form.cleaned_data.get("DELETE"):
                continue
            name = (form.cleaned_data.get("name") or "").strip()
            if not name:
                continue
            active_rows += 1
            key = name.lower()
            if key in seen:
                raise ValidationError(_("Duplicate part names are not allowed."))
            seen.add(key)

        if active_rows < 1:
            raise ValidationError(_("At least one part is required."))

    def to_dicts(self) -> list[dict]:
        rows = []
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or not form.cleaned_data:
                continue
            if form.cleaned_data.get("DELETE"):
                continue
            name = (form.cleaned_data.get("name") or "").strip()
            if name:
                rows.append({"name": name, "quantity": form.cleaned_data["quantity"]})
        return rows


ItemPartFormSet = inlineformset_factory(
    Item,
    ItemPart,
    form=ItemPartForm,
    formset=BaseItemPartFormSet,
    can_delete=True,
    extra=0,
    min_num=1,
    validate_min=True,
)
