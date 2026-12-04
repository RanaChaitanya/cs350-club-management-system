from datetime import timedelta

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.models import Member

DATETIME_INPUT_FORMAT = "%Y-%m-%dT%H:%M"


class InvitationForm(forms.Form):
    note = forms.CharField(
        required=False,
        max_length=100,
        label=_("Note"),
        help_text=_("Optional label, for example the member's name."),
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    expires_at = forms.DateTimeField(
        label=_("Expires at"),
        input_formats=[DATETIME_INPUT_FORMAT],
        widget=forms.DateTimeInput(
            format=DATETIME_INPUT_FORMAT,
            attrs={"class": "form-control", "type": "datetime-local"},
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.fields["expires_at"].initial = timezone.localtime() + timedelta(days=7)

    def clean_expires_at(self):
        expires_at = self.cleaned_data["expires_at"]
        if expires_at <= timezone.now():
            raise ValidationError(_("The expiry date must be in the future."))
        return expires_at

    def clean_note(self) -> str:
        return (self.cleaned_data.get("note") or "").strip()


class SignupForm(forms.Form):
    code = forms.CharField(
        max_length=8,
        label=_("Invitation code"),
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
                "autocapitalize": "characters",
                "placeholder": "ABCD2345",
            }
        ),
    )
    user_id = forms.CharField(
        max_length=50,
        label=_("User ID"),
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "username"}),
    )
    name = forms.CharField(
        max_length=100,
        label=_("Name"),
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

    def clean_code(self) -> str:
        return (self.cleaned_data.get("code") or "").strip().upper()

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
