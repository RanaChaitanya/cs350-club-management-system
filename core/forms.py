from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from core.models import Member


class ClubSetupForm(forms.Form):
    club_name = forms.CharField(
        max_length=100,
        label=_("Club name"),
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Example Club"}),
    )
    user_id = forms.CharField(
        max_length=50,
        label=_("Manager user ID"),
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "username"}),
    )
    name = forms.CharField(
        max_length=100,
        label=_("Manager name"),
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}),
    )
    contact_number = forms.CharField(
        required=False,
        max_length=20,
        label=_("Contact number"),
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "tel"}),
    )
    password1 = forms.CharField(
        label=_("Password"),
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label=_("Confirm password"),
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )

    def clean_club_name(self) -> str:
        club_name = (self.cleaned_data.get("club_name") or "").strip()
        if not club_name:
            raise ValidationError(_("A club name is required."))
        return club_name

    def clean_user_id(self) -> str:
        user_id = (self.cleaned_data.get("user_id") or "").strip()
        if not user_id:
            raise ValidationError(_("A user ID is required."))
        if Member.objects.filter(user_id=user_id).exists():
            raise ValidationError(_("That user ID is already taken."))
        return user_id

    def clean_name(self) -> str:
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise ValidationError(_("A name is required."))
        return name

    def clean_contact_number(self) -> str:
        return (self.cleaned_data.get("contact_number") or "").strip()

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", _("The two passwords do not match."))

        if password1 and not self.has_error("password1"):
            candidate = Member(
                user_id=cleaned.get("user_id", ""),
                name=cleaned.get("name", ""),
            )
            try:
                validate_password(password1, candidate)
            except ValidationError as exc:
                self.add_error("password1", exc)

        return cleaned
