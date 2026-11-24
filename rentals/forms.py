from django import forms
from django.utils.translation import gettext_lazy as _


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
