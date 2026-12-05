from django import forms
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.utils.translation import gettext_lazy as _

from core.models import Member, RoleType


class InvitationIssueForm(forms.Form):
    note = forms.CharField(
        label=_("Invitee note (optional)"),
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )


class StyledFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


class SignupForm(StyledFormMixin, UserCreationForm):
    invitation_code = forms.RegexField(
        regex=r"^[A-Za-z0-9]{8}$",
        max_length=8,
        label=_("Invitation code"),
        error_messages={"invalid": _("Enter the eight letters and digits of your invitation code.")},
    )
    contact_number = forms.CharField(max_length=20, label=_("Contact number"))

    class Meta:
        model = Member
        fields = ("invitation_code", "user_id", "name", "contact_number")
        labels = {"user_id": _("User ID"), "name": _("Name")}


class ContactForm(StyledFormMixin, forms.ModelForm):
    contact_number = forms.CharField(max_length=20, label=_("Contact number"))

    class Meta:
        model = Member
        fields = ("contact_number",)


class MemberPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            # Preserve concurrent role, contact, and deactivation changes.
            user.save(update_fields=["password"])
        return user


class MemberActionForm(forms.Form):
    expected_role = forms.ChoiceField(choices=RoleType.choices, widget=forms.HiddenInput)
    expected_active = forms.BooleanField(required=False, widget=forms.HiddenInput)
