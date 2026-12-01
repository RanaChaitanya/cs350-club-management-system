from django import forms
from django.core.exceptions import ValidationError
from core.models import CheckInResult

from core.photos import PhotosField
from core.models import WarningChannel, RentalStatus

class ReturnRequestForm(forms.Form):
    condition_note = forms.CharField(
        label="Condition Note (optional)",
        required=False,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )
    photos = PhotosField(min_count=0)
    version = forms.IntegerField(
        min_value=1,
        widget=forms.HiddenInput,
    )


class CancelReturnRequestForm(forms.Form):
    version = forms.IntegerField(min_value=1)


class CheckInForm(forms.Form):
    photos = PhotosField(min_count=1)

    result = forms.ChoiceField(
        label="Check-in Result",
        choices=CheckInResult.choices,
        widget=forms.RadioSelect,
    )

    note = forms.CharField(
        label="Condition Note",
        required=False,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )

    version = forms.IntegerField(
        min_value=1,
        widget=forms.HiddenInput,
    )

    def __init__(self, *args, parts, **kwargs):
        super().__init__(*args, **kwargs)
        self.parts = list(parts)

        for part in self.parts:
            self.fields[f"part_{part.pk}_present"] = forms.BooleanField(
                label=f"{part.part_name} × {part.expected_quantity}",
                required=False,
                widget=forms.CheckboxInput(attrs={
                    "class": "form-check-input",
                }),
            )

            self.fields[f"part_{part.pk}_note"] = forms.CharField(
                required=False,
                max_length=200,
                strip=True,
                widget=forms.TextInput(attrs={
                    "class": "form-control",
                    "placeholder": "Note (optional)",
                    "aria-label": f"Note for {part.part_name}",
                }),
            )

    def clean(self):
        data = super().clean()

        if data.get("result") == CheckInResult.DAMAGED_OR_MISSING:
            if not data.get("note"):
                self.add_error("note", "A reason is required for damaged or missing parts.",)

        if data.get("result") == CheckInResult.OK:
            if any(not data.get(f"part_{part.pk}_present") for part in self.parts):
                self.add_error("result", "Select Damaged or missing if any part is missing.",)
        return data

    def checklist(self):
        return {
            part.pk: (self.cleaned_data[f"part_{part.pk}_present"], self.cleaned_data[f"part_{part.pk}_note"],)
            for part in self.parts
        }

    @property
    def checklist_rows(self):
        for part in self.parts:
            yield (part, self[f"part_{part.pk}_present"], self[f"part_{part.pk}_note"],)


class RejectReturnForm(forms.Form):
    reason = forms.CharField(
        label="Rejection Reason",
        required=True,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )
    version = forms.IntegerField( min_value=1, widget=forms.HiddenInput,)

class WarningForm(forms.Form):
    channel = forms.ChoiceField(
        label="Warning Method",
        choices=WarningChannel.choices,
        widget=forms.Select(attrs={
            "class": "form-select",
        }),
    )
    note = forms.CharField(
        label="Warning Note",
        required=False,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput,)


class MarkLostForm(forms.Form):
    reason = forms.CharField(
        label="Reason",
        required=True,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput,)


class LostSettlementForm(forms.Form):
    note = forms.CharField(
        label="Settlement Note",
        required=True,
        max_length=500,
        strip=True,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
        }),
    )
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput,)


class RentalHistoryFilterForm(forms.Form):
    start_date = forms.DateField(
        label="From",
        required=False,
        widget=forms.DateInput(attrs={
            "class": "form-control",
            "type": "date",
        }),
    )

    end_date = forms.DateField(
        label="To",
        required=False,
        widget=forms.DateInput(attrs={
            "class": "form-control",
            "type": "date",
        }),
    )

    status = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All statuses"),
            *RentalStatus.choices,
        ],
        widget=forms.Select(attrs={
            "class": "form-select",
        }),
    )

    member = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Name or user ID",
        }),
    )

    item = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Name or item number",
        }),
    )

    def clean(self):
        data = super().clean()
        start = data.get("start_date")
        end = data.get("end_date")
        if start and end and start > end:
            self.add_error("end_date", "The end date must be on or after the start date.",)
        return data