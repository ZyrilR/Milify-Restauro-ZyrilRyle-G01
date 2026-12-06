from django.contrib import admin

from .models import (
    Milestone,
    Notification,
    Project,
    ProjectInvitation,
    ProjectMember,
    ProjectPhase,
    ProjectTemplate,
    Task,
    TaskAssignment,
    TemplateMilestone,
    TemplatePhase,
    TemplateTask,
)


@admin.register(ProjectTemplate)
class ProjectTemplateAdmin(admin.ModelAdmin):
    list_display = ["name", "created_at"]


@admin.register(TemplatePhase)
class TemplatePhaseAdmin(admin.ModelAdmin):
    list_display = ["template", "sequence_order", "name"]


@admin.register(TemplateMilestone)
class TemplateMilestoneAdmin(admin.ModelAdmin):
    list_display = ["template_phase", "sequence_order", "name"]


@admin.register(TemplateTask)
class TemplateTaskAdmin(admin.ModelAdmin):
    list_display = ["template_milestone", "sequence_order", "title", "priority"]


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "template", "invite_code", "created_at", "updated_at"]


@admin.register(ProjectMember)
class ProjectMemberAdmin(admin.ModelAdmin):
    list_display = ["project", "user", "joined_at"]


@admin.register(ProjectInvitation)
class ProjectInvitationAdmin(admin.ModelAdmin):
    list_display = ["project", "invitee", "invited_by", "status", "created_at"]


@admin.register(ProjectPhase)
class ProjectPhaseAdmin(admin.ModelAdmin):
    list_display = ["project", "sequence_order", "name"]


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    list_display = ["name", "phase", "status", "due_date", "created_at"]


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ["title", "milestone", "priority", "status", "deadline", "updated_at"]


@admin.register(TaskAssignment)
class TaskAssignmentAdmin(admin.ModelAdmin):
    list_display = ["task", "project_member", "assigned_at"]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["recipient", "category", "project", "is_read", "created_at"]
    list_filter = ["category", "is_read"]
