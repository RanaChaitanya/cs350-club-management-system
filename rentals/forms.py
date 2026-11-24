from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from core.photos import MAX_PHOTOS, PhotosField

from . import services


class RentalRequestForm(forms.Form):
    purpose_note = forms.CharField(
        label=_("Purpose (optional)"),
        required=False,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class RejectRequestForm(forms.Form):
    reason = forms.CharField(required=True, max_length=500, strip=True)


class RevokeApprovalForm(forms.Form):
    reason = forms.CharField(required=False, max_length=500, strip=True)


class HandoverForm(forms.Form):
    photos = PhotosField(min_count=1, max_count=MAX_PHOTOS)
    rental_days = forms.TypedChoiceField(
        label=_("Rental period"),
        coerce=int,
        initial=services.DEFAULT_RENTAL_DAYS,
        widget=forms.Select(attrs={"class": "form-select", "aria-describedby": "due-date-help"}),
    )
    note = forms.CharField(
        label=_("Note (optional)"),
        required=False,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 2, "class": "form-control"}),
    )
    parts_snapshot = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, parts, **kwargs):
        super().__init__(*args, **kwargs)
        self.parts = list(parts)
        self.initial["parts_snapshot"] = ",".join(
            str(pk) for pk in sorted(part.pk for part in self.parts)
        )
        now = timezone.now()
        choices = []
        for days in range(services.MIN_RENTAL_DAYS, services.MAX_RENTAL_DAYS + 1):
            due = services.compute_due_at(handed_over_at=now, days=days)
            label = ngettext("%(days)s day (due %(due)s)", "%(days)s days (due %(due)s)", days)
            choices.append((days, label % {"days": days, "due": due.strftime("%Y-%m-%d %H:%M")}))
        self.fields["rental_days"].choices = choices

        for part in self.parts:
            self.fields[f"part_{part.pk}_present"] = forms.BooleanField(
                label=_("%(name)s × %(quantity)s") % {"name": part.name, "quantity": part.quantity},
                required=False,
                widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
            )
            self.fields[f"part_{part.pk}_note"] = forms.CharField(
                label=_("Note for %(part)s (optional)") % {"part": part.name},
                required=False,
                max_length=200,
                widget=forms.TextInput(attrs={"class": "form-control"}),
            )

    def clean(self):
        cleaned_data = super().clean()
        if (
            self.add_prefix("parts_snapshot") in self.data
            and "parts_snapshot" in cleaned_data
            and cleaned_data["parts_snapshot"] != self.initial["parts_snapshot"]
        ):
            raise ValidationError(services.PARTS_CHANGED_MESSAGE)
        return cleaned_data

    def checklist(self) -> dict[int, tuple[bool, str]]:
        return {
            part.pk: (
                self.cleaned_data[f"part_{part.pk}_present"],
                self.cleaned_data[f"part_{part.pk}_note"],
            )
            for part in self.parts
        }

    @property
    def checklist_rows(self):
        for part in self.parts:
            yield part, self[f"part_{part.pk}_present"], self[f"part_{part.pk}_note"]
