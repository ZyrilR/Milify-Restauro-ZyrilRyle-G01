from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import CustomUser


class MilifyAuthenticationForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Please enter a correct username or email and password.",
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request=request, *args, **kwargs)
        self.fields["username"].label = "Username or email"
        self.fields["username"].widget.attrs.update(
            {
                "placeholder": "Username or email",
                "autocomplete": "username",
            }
        )

    def clean(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        password = self.cleaned_data.get("password")

        if identifier and password:
            self.user_cache = authenticate(
                self.request, username=identifier, password=password
            )
            if self.user_cache is None and "@" in identifier:
                matched_user = CustomUser.objects.filter(email__iexact=identifier).first()
                if matched_user is not None:
                    self.user_cache = authenticate(
                        self.request,
                        username=matched_user.username,
                        password=password,
                    )
            if self.user_cache is None:
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data


class CustomUserCreationForm(UserCreationForm):
    role = forms.ChoiceField(
        choices=[("", "Choose your role"), *CustomUser.Role.choices],
        help_text="Choose one role for your account. This cannot be changed later.",
    )

    class Meta(UserCreationForm.Meta):
        model = CustomUser
        fields = ("full_name", "username", "email", "role")
        error_messages = {
            "email": {
                "unique": "An account with this email address already exists.",
            },
        }

    def clean_full_name(self):
        full_name = self.cleaned_data["full_name"].strip()
        if not full_name:
            raise forms.ValidationError("Full name cannot be blank.")
        return full_name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists."
            )
        return email


class ProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = ("full_name", "email")
        error_messages = {
            "email": {
                "unique": "An account with this email address already exists.",
            },
        }

    def clean_full_name(self):
        full_name = self.cleaned_data["full_name"].strip()
        if not full_name:
            raise forms.ValidationError("Full name cannot be blank.")
        return full_name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if (
            CustomUser.objects.filter(email__iexact=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise forms.ValidationError(
                "An account with this email address already exists."
            )
        return email
