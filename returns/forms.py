from django import forms

from core.photos import PhotosField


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