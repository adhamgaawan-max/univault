# SR-09: input is validated by these forms before it reaches the ORM
from django import forms
from django.contrib.auth.models import Group

from core import roles as r

from .models import User, UserRole


class OTPTokenForm(forms.Form):
    token = forms.CharField(label="6-digit code", min_length=6, max_length=6,
                            widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}))

    def clean_token(self):
        token = self.cleaned_data["token"]
        if not token.isdigit():
            raise forms.ValidationError("Enter the 6 digits from your authenticator app.")
        return token


class ConsentForm(forms.Form):
    accept_aup = forms.BooleanField(label="I accept the acceptable use policy")
    accept_privacy = forms.BooleanField(label="I have read the privacy notice")


class NewAccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "university_id", "first_name", "last_name", "email"]


class StaffAccountForm(NewAccountForm):
    role = forms.ModelChoiceField(queryset=Group.objects.exclude(name=r.STUDENT))
    scope_type = forms.ChoiceField(choices=UserRole.SCOPE_CHOICES)
    scope_id = forms.UUIDField(required=False, help_text="ID of the faculty, department, programme, module or student")


class RoleAssignForm(forms.Form):
    role = forms.ModelChoiceField(queryset=Group.objects.all())
    scope_type = forms.ChoiceField(choices=UserRole.SCOPE_CHOICES)
    scope_id = forms.UUIDField(required=False)
    expires_at = forms.DateTimeField(required=False, help_text="Optional, for time-limited roles (YYYY-MM-DD HH:MM)")

    def clean(self):
        data = super().clean()
        if data.get("scope_type") != "university" and not data.get("scope_id"):
            raise forms.ValidationError("A scope ID is needed unless the scope is the whole university.")
        return data


class UserSearchForm(forms.Form):
    q = forms.CharField(label="Username or university ID", max_length=150)
