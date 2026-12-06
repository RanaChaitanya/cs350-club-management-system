import phonenumbers
from django import forms
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.core.exceptions import ValidationError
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


class ContactNumberField(forms.RegexField):
    def __init__(self):
        super().__init__(
            regex=r"\A\+?[0-9 ().-]+\Z",
            max_length=40,
            label=_("Contact number"),
            help_text=_(
                "Use a Korean number or include the country code, for example +1 202 555 0123."
            ),
            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
            error_messages={
                "invalid": _(
                    "Enter a valid phone number. Include + and the country code for numbers outside Korea."
                ),
            },
        )

    def clean(self, value):
        value = super().clean(value)
        try:
            number = phonenumbers.parse(value, "KR")
        except phonenumbers.NumberParseException as error:
            raise ValidationError(self.error_messages["invalid"], code="invalid") from error

        if not phonenumbers.is_valid_number(number):
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


class SignupForm(StyledFormMixin, UserCreationForm):
    invitation_code = forms.RegexField(
        regex=r"^[A-Za-z0-9]{8}$",
        max_length=8,
        label=_("Invitation code"),
        error_messages={"invalid": _("Enter the eight letters and digits of your invitation code.")},
    )
    contact_number = ContactNumberField()

    class Meta:
        model = Member
        fields = ("invitation_code", "user_id", "name", "contact_number")
        labels = {"user_id": _("User ID"), "name": _("Name")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.is_bound:
            self.fields["user_id"].widget.attrs.pop("autofocus", None)


class ContactForm(StyledFormMixin, forms.ModelForm):
    contact_number = ContactNumberField()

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
