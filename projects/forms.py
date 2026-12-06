import re

from django import forms
from django.db.models import Max

from .models import (
    Milestone,
    Project,
    ProjectMember,
    ProjectPhase,
    ProjectTemplate,
    Task,
    TaskAssignment,
)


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


class ProjectCreateForm(ProjectForm):
    class Meta(ProjectForm.Meta):
        fields = ("name", "template", "description")
        help_texts = {
            "template": "Optional. Selecting a template automatically creates its predefined phases, starter milestones, and tasks.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["template"].required = False
        self.fields["template"].empty_label = "No template (start blank)"
        self.fields["template"].queryset = ProjectTemplate.objects.order_by("name")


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


class ProjectPhaseForm(forms.ModelForm):
    class Meta:
        model = ProjectPhase
        fields = ("name", "sequence_order", "description")
        error_messages = {
            "name": {
                "required": "Phase name cannot be blank.",
            },
        }
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "placeholder": "e.g. Planning & Requirements",
                }
            ),
            "sequence_order": forms.NumberInput(
                attrs={
                    "min": 1,
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Describe what happens in this phase...",
                }
            ),
        }

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sequence_order"].required = False
        if project is not None and not self.instance.pk:
            self.instance.project = project

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Phase name cannot be blank.")
        return name

    def clean_description(self):
        return self.cleaned_data.get("description", "").strip()

    def clean_sequence_order(self):
        sequence_order = self.cleaned_data.get("sequence_order")
        if sequence_order is None:
            if self.instance.pk:
                return self.instance.sequence_order
            if self.instance.project_id:
                max_order = (
                    self.instance.project.phases.aggregate(Max("sequence_order"))[
                        "sequence_order__max"
                    ]
                    or 0
                )
                return max_order + 1
            raise forms.ValidationError("Sequence order must be at least 1.")
        if sequence_order < 1:
            raise forms.ValidationError("Sequence order must be at least 1.")
        project = self.instance.project if self.instance.project_id else None
        if project is not None:
            duplicate = ProjectPhase.objects.filter(
                project=project,
                sequence_order=sequence_order,
            )
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise forms.ValidationError(
                    "A phase with this sequence number already exists in this project."
                )
        return sequence_order


class MilestoneForm(forms.ModelForm):
    class Meta:
        model = Milestone
        fields = ("name", "status", "due_date", "description")
        error_messages = {
            "name": {
                "required": "Milestone name cannot be blank.",
            },
        }
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "placeholder": "e.g. Database Schema Finalized",
                }
            ),
            "due_date": forms.DateInput(
                attrs={
                    "type": "date",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Describe this milestone...",
                }
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Milestone name cannot be blank.")
        return name

    def clean_description(self):
        return self.cleaned_data.get("description", "").strip()


class TaskForm(forms.ModelForm):
    assignees = forms.ModelMultipleChoiceField(
        queryset=ProjectMember.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Members assigned",
        help_text="Optional. Select one or more project members.",
    )

    class Meta:
        model = Task
        fields = ("title", "priority", "status", "deadline", "description")
        error_messages = {
            "title": {
                "required": "Task title cannot be blank.",
            },
        }
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "placeholder": "e.g. Implement login validation",
                }
            ),
            "deadline": forms.DateInput(
                attrs={
                    "type": "date",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Describe the task...",
                }
            ),
        }

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        if project is not None:
            self.fields["assignees"].queryset = (
                ProjectMember.objects.filter(project=project)
                .select_related("user")
                .order_by("user__username")
            )
            self.fields["assignees"].label_from_instance = (
                lambda member: (
                    f"{member.user.full_name} (@{member.user.username})"
                    if member.user.full_name
                    else f"@{member.user.username}"
                )
            )
            if self.instance.pk and not self.is_bound:
                self.fields["assignees"].initial = list(
                    self.instance.assignments.values_list(
                        "project_member_id", flat=True
                    )
                )

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if not title:
            raise forms.ValidationError("Task title cannot be blank.")
        return title

    def clean_description(self):
        return self.cleaned_data.get("description", "").strip()

    def save_assignments(self, task):
        selected_members = list(self.cleaned_data.get("assignees", []))
        selected_ids = [member.pk for member in selected_members]
        task.assignments.exclude(project_member_id__in=selected_ids).delete()
        for member in selected_members:
            TaskAssignment.objects.get_or_create(task=task, project_member=member)


class MemberTaskStatusForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ("status",)


class TaskFilterForm(forms.Form):
    q = forms.CharField(
        required=False,
        label="Search tasks",
        widget=forms.TextInput(
            attrs={
                "placeholder": "Search by task title...",
            }
        ),
    )
    status = forms.ChoiceField(
        required=False,
        label="Status",
        choices=[("", "All statuses"), *Task.Status.choices],
    )
    priority = forms.ChoiceField(
        required=False,
        label="Priority",
        choices=[("", "All priorities"), *Task.Priority.choices],
    )
    milestone = forms.ModelChoiceField(
        queryset=Milestone.objects.none(),
        required=False,
        empty_label="All milestones",
        label="Milestone",
    )
    assignee = forms.ChoiceField(
        required=False,
        label="Assignee",
        choices=[("", "All assignees"), ("unassigned", "Unassigned")],
    )
    deadline = forms.ChoiceField(
        required=False,
        label="Deadline",
        choices=[
            ("", "Any deadline"),
            ("overdue", "Overdue"),
            ("upcoming", "Upcoming"),
            ("no_deadline", "No deadline"),
        ],
    )

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        if project is not None:
            self.fields["milestone"].queryset = (
                Milestone.objects.filter(phase__project=project)
                .select_related("phase")
                .order_by("phase__sequence_order", "created_at", "milestone_id")
            )
            self.fields["milestone"].label_from_instance = (
                lambda m: f"{m.phase.sequence_order}. {m.phase.name} - {m.name}"
            )
            members = (
                ProjectMember.objects.filter(project=project)
                .select_related("user")
                .order_by("user__username")
            )
            self.fields["assignee"].choices = [
                ("", "All assignees"),
                ("unassigned", "Unassigned"),
                *[
                    (
                        str(member.pk),
                        f"{member.user.full_name} (@{member.user.username})"
                        if member.user.full_name
                        else f"@{member.user.username}",
                    )
                    for member in members
                ],
            ]
