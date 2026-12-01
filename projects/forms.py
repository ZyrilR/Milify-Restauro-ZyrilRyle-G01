import re

from django import forms

from .models import Project


INVITE_CODE_PATTERN = re.compile(r"^[A-Z0-9]{6}$")


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ("name", "description")
        error_messages = {
            "name": {
                "required": "Project name cannot be blank.",
            },
        }
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "placeholder": "e.g. Mobile App Redesign",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 5,
                    "placeholder": "Describe the project...",
                }
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Project name cannot be blank.")
        return name

    def clean_description(self):
        return self.cleaned_data.get("description", "").strip()


class ProjectUsernameInviteForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        label="Username",
        help_text="Enter the member's username, with or without @.",
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lstrip("@").strip()
        if not username:
            raise forms.ValidationError("Enter a valid username.")
        return username


class ProjectInviteCodeForm(forms.Form):
    code = forms.CharField(
        min_length=6,
        max_length=6,
        label="Invite code",
    )

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if not INVITE_CODE_PATTERN.fullmatch(code):
            raise forms.ValidationError(
                "Invite code must be six uppercase letters or digits."
            )
        return code
