from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Value
from django.db.models.functions import Trim
from django.db.models.lookups import GreaterThan


INVITE_CODE_VALIDATOR = RegexValidator(
    regex=r"^[A-Z0-9]{6}$",
    message="Invite code must be six uppercase letters or digits.",
)


class ProjectTemplate(models.Model):
    template_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="project_template_name_not_blank",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Template name cannot be blank."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class TemplatePhase(models.Model):
    template_phase_id = models.BigAutoField(primary_key=True)
    template = models.ForeignKey(
        ProjectTemplate,
        on_delete=models.CASCADE,
        related_name="phases",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    sequence_order = models.PositiveIntegerField()

    class Meta:
        ordering = ["sequence_order", "template_phase_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="template_phase_name_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(sequence_order__gte=1),
                name="template_phase_sequence_order_gte_1",
            ),
            models.UniqueConstraint(
                fields=["template", "sequence_order"],
                name="unique_template_phase_order",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Template phase name cannot be blank."})
        if self.sequence_order is not None and self.sequence_order < 1:
            raise ValidationError(
                {"sequence_order": "Sequence order must be at least 1."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.template.name} - {self.sequence_order}. {self.name}"


class TemplateMilestone(models.Model):
    template_milestone_id = models.BigAutoField(primary_key=True)
    template_phase = models.ForeignKey(
        TemplatePhase,
        on_delete=models.CASCADE,
        related_name="milestones",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    sequence_order = models.PositiveIntegerField()

    class Meta:
        ordering = ["sequence_order", "template_milestone_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="template_milestone_name_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(sequence_order__gte=1),
                name="template_milestone_sequence_order_gte_1",
            ),
            models.UniqueConstraint(
                fields=["template_phase", "sequence_order"],
                name="unique_template_milestone_order",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Template milestone name cannot be blank."})
        if self.sequence_order is not None and self.sequence_order < 1:
            raise ValidationError(
                {"sequence_order": "Sequence order must be at least 1."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.template_phase} - {self.sequence_order}. {self.name}"


class TemplateTask(models.Model):
    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"

    template_task_id = models.BigAutoField(primary_key=True)
    template_milestone = models.ForeignKey(
        TemplateMilestone,
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
    )
    sequence_order = models.PositiveIntegerField()

    class Meta:
        ordering = ["sequence_order", "template_task_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("title"), Value("")),
                name="template_task_title_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(priority__in=["LOW", "MEDIUM", "HIGH"]),
                name="template_task_priority_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(sequence_order__gte=1),
                name="template_task_sequence_order_gte_1",
            ),
            models.UniqueConstraint(
                fields=["template_milestone", "sequence_order"],
                name="unique_template_task_order",
            ),
        ]

    def clean(self):
        super().clean()
        if self.title and not self.title.strip():
            raise ValidationError({"title": "Template task title cannot be blank."})
        if self.sequence_order is not None and self.sequence_order < 1:
            raise ValidationError(
                {"sequence_order": "Sequence order must be at least 1."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.template_milestone.name} - {self.title}"


class Project(models.Model):
    project_id = models.BigAutoField(primary_key=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="owned_projects",
    )
    template = models.ForeignKey(
        ProjectTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="projects",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    invite_code = models.CharField(
        max_length=6,
        unique=True,
        null=True,
        blank=True,
        validators=[INVITE_CODE_VALIDATOR],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "dashboard_project"
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="project_name_not_blank",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Project name cannot be blank."})
        if self.invite_code == "":
            self.invite_code = None

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProjectMember(models.Model):
    project_member_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_memberships",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "dashboard_projectmember"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="unique_project_member",
            ),
        ]

    def clean(self):
        super().clean()
        if self.project_id and self.user_id and self.project.owner_id == self.user_id:
            raise ValidationError(
                {"user": "A project owner cannot also be a member of that project."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user} - {self.project}"


class ProjectInvitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_project_invitations",
    )
    invitee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_project_invitations",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "invitee"],
                condition=models.Q(status="pending"),
                name="unique_pending_project_invitation",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "accepted", "declined"]),
                name="project_invitation_status_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if self.project_id and self.invited_by_id != self.project.owner_id:
            raise ValidationError({"invited_by": "Only the project owner can invite users."})
        if self.project_id and self.invitee_id == self.project.owner_id:
            raise ValidationError({"invitee": "A project owner cannot join their own project."})
        if (
            self.status == self.Status.PENDING
            and self.project_id
            and self.invitee_id
            and ProjectMember.objects.filter(
                project_id=self.project_id,
                user_id=self.invitee_id,
            ).exists()
        ):
            raise ValidationError({"invitee": "This user is already a project member."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.invitee} invited to {self.project}"


class ProjectPhase(models.Model):
    phase_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="phases",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    sequence_order = models.PositiveIntegerField()

    class Meta:
        ordering = ["sequence_order", "phase_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="project_phase_name_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(sequence_order__gte=1),
                name="project_phase_sequence_order_gte_1",
            ),
            models.UniqueConstraint(
                fields=["project", "sequence_order"],
                name="unique_project_phase_order",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Phase name cannot be blank."})
        if self.sequence_order is not None and self.sequence_order < 1:
            raise ValidationError(
                {"sequence_order": "Sequence order must be at least 1."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.sequence_order}. {self.name}"


class Milestone(models.Model):
    class Status(models.TextChoices):
        NOT_STARTED = "NOT_STARTED", "Not started"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        COMPLETED = "COMPLETED", "Completed"

    milestone_id = models.BigAutoField(primary_key=True)
    phase = models.ForeignKey(
        ProjectPhase,
        on_delete=models.CASCADE,
        related_name="milestones",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NOT_STARTED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "milestone_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("name"), Value("")),
                name="milestone_name_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["NOT_STARTED", "IN_PROGRESS", "COMPLETED"]
                ),
                name="milestone_status_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name and not self.name.strip():
            raise ValidationError({"name": "Milestone name cannot be blank."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Task(models.Model):
    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"

    class Status(models.TextChoices):
        TO_DO = "TO_DO", "To do"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        COMPLETED = "COMPLETED", "Completed"

    task_id = models.BigAutoField(primary_key=True)
    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
    )
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.TO_DO,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "task_id"]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("title"), Value("")),
                name="task_title_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(priority__in=["LOW", "MEDIUM", "HIGH"]),
                name="task_priority_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["TO_DO", "IN_PROGRESS", "COMPLETED"]
                ),
                name="task_status_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if self.title and not self.title.strip():
            raise ValidationError({"title": "Task title cannot be blank."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class TaskAssignment(models.Model):
    assignment_id = models.BigAutoField(primary_key=True)
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    project_member = models.ForeignKey(
        ProjectMember,
        on_delete=models.CASCADE,
        related_name="task_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["assigned_at", "assignment_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["task", "project_member"],
                name="unique_task_assignment",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.task_id
            and self.project_member_id
            and self.task.milestone.phase.project_id != self.project_member.project_id
        ):
            raise ValidationError(
                {
                    "project_member": "Assigned member must belong to the same project as the task."
                }
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.task.title} -> {self.project_member.user}"


class Notification(models.Model):
    class Category(models.TextChoices):
        TASK_ASSIGNED = "TASK_ASSIGNED", "Task assigned"
        TASK_COMPLETED = "TASK_COMPLETED", "Task completed"
        TASK_STATUS_UPDATED = "TASK_STATUS_UPDATED", "Task status updated"
        INVITATION_ACCEPTED = "INVITATION_ACCEPTED", "Invitation accepted"
        INVITATION_DECLINED = "INVITATION_DECLINED", "Invitation declined"
        MEMBER_REMOVED = "MEMBER_REMOVED", "Removed from project"

    notification_id = models.BigAutoField(primary_key=True)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triggered_notifications",
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    category = models.CharField(
        max_length=25,
        choices=Category.choices,
    )
    message = models.CharField(max_length=255)
    target_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-notification_id"]
        indexes = [
            models.Index(
                fields=["recipient", "is_read", "-created_at"],
                name="notif_recipient_read_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Trim("message"), Value("")),
                name="notification_message_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    category__in=[
                        "TASK_ASSIGNED",
                        "TASK_COMPLETED",
                        "TASK_STATUS_UPDATED",
                        "INVITATION_ACCEPTED",
                        "INVITATION_DECLINED",
                        "MEMBER_REMOVED",
                    ]
                ),
                name="notification_category_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if self.message and not self.message.strip():
            raise ValidationError({"message": "Notification message cannot be blank."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.recipient} - {self.get_category_display()}"
