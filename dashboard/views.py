from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone

from projects.models import (
    Project,
    Task,
    TaskAssignment,
)
from projects.progress import build_project_progress_map
from projects.views import get_templates_for_picker


def _flag_due(items, attr, today):
    for item in items:
        value = getattr(item, attr)
        item.is_overdue = value < today
        item.is_due_today = value == today


def _recent_tasks_for_projects(project_ids):
    if not project_ids:
        return []
    return list(
        Task.objects.filter(milestone__phase__project_id__in=project_ids)
        .select_related(
            "milestone",
            "milestone__phase",
            "milestone__phase__project",
        )
        .prefetch_related("assignments__project_member__user")
        .order_by("-updated_at")[:4]
    )


def _build_owner_overview(owner_user):
    owned_ids = list(
        Project.objects.filter(owner=owner_user).values_list("project_id", flat=True)
    )
    if not owned_ids:
        return {
            "due_tasks": [],
            "due_tasks_total": 0,
            "overdue_tasks_count": 0,
            "recent_updates": [],
        }

    today = timezone.localdate()
    tasks_qs = (
        Task.objects.filter(milestone__phase__project_id__in=owned_ids, deadline__isnull=False)
        .exclude(status=Task.Status.COMPLETED)
        .select_related("milestone", "milestone__phase", "milestone__phase__project")
        .order_by("deadline", "created_at")
    )
    due_tasks_total = tasks_qs.count()
    overdue_tasks_count = tasks_qs.filter(deadline__lt=today).count()
    due_tasks = list(tasks_qs[:4])
    _flag_due(due_tasks, "deadline", today)

    return {
        "due_tasks": due_tasks,
        "due_tasks_total": due_tasks_total,
        "overdue_tasks_count": overdue_tasks_count,
        "recent_updates": _recent_tasks_for_projects(owned_ids),
    }


def _build_member_overview(member_user, assigned_tasks):
    today = timezone.localdate()
    dated_open = [
        a.task
        for a in assigned_tasks
        if a.task.status != Task.Status.COMPLETED and a.task.deadline is not None
    ]
    due_tasks_total = len(dated_open)
    overdue_tasks_count = sum(1 for t in dated_open if t.deadline < today)
    due_tasks = dated_open[:4]
    _flag_due(due_tasks, "deadline", today)

    joined_ids = list(member_user.project_memberships.values_list("project_id", flat=True))
    return {
        "due_tasks": due_tasks,
        "due_tasks_total": due_tasks_total,
        "overdue_tasks_count": overdue_tasks_count,
        "recent_updates": _recent_tasks_for_projects(joined_ids),
    }


TEMPLATE_PILL_VARIANTS = {
    "Capstone / Research System": "template-pill-sage",
    "Mobile Application": "template-pill-mint",
    "Web Application": "template-pill-sky",
    "API / Backend Service": "template-pill-amber",
}
VALID_STATUS_FILTERS = {"all", "in_progress", "completed"}


def _template_pill_variant(template):
    if template is None:
        return "template-pill-lavender"
    return TEMPLATE_PILL_VARIANTS.get(template.name, "template-pill-lavender")


def _project_progress_state(progress):
    total_tasks = progress["total_tasks"]
    completed_tasks = progress["completed_tasks"]
    total_milestones = progress["total_milestones"]
    completed_milestones = progress["completed_milestones"]
    if (total_tasks > 0 and completed_tasks == total_tasks) or (
        total_tasks == 0
        and total_milestones > 0
        and completed_milestones == total_milestones
    ):
        return "completed"
    if completed_tasks > 0 or completed_milestones > 0:
        return "in_progress"
    return "not_started"


def _parse_status_filter(request):
    value = request.GET.get("status", "all").strip().lower()
    return value if value in VALID_STATUS_FILTERS else "all"


def _filter_items_by_status(items, status_filter):
    if status_filter == "completed":
        return [item for item in items if item.progress_state == "completed"]
    if status_filter == "in_progress":
        return [item for item in items if item.progress_state != "completed"]
    return items


@login_required
def dashboard(request):
    if request.user.role == request.user.Role.OWNER:
        return redirect("owner_dashboard")
    return redirect("member_dashboard")


@login_required
def owner_dashboard(request):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "You do not have permission to access the owner workspace.")
        return redirect("dashboard")
    project_query = request.GET.get("q", "").strip()
    status_filter = _parse_status_filter(request)
    projects = (
        Project.objects.filter(owner=request.user)
        .select_related("owner", "template")
        .annotate(member_count=Count("memberships", distinct=True))
        .order_by("-updated_at")
    )
    if project_query:
        projects = projects.filter(name__icontains=project_query)
    projects = list(projects)
    progress_map = build_project_progress_map([project.pk for project in projects])
    for project in projects:
        project.progress = progress_map[project.pk]
        project.progress_state = _project_progress_state(project.progress)
        project.template_variant = _template_pill_variant(project.template)
    projects = _filter_items_by_status(projects, status_filter)
    return render(
        request,
        "dashboard/owner.html",
        {
            "projects": projects,
            "project_query": project_query,
            "status_filter": status_filter,
            "workspace_overview": _build_owner_overview(request.user),
            "templates": get_templates_for_picker(),
        },
    )


@login_required
def member_dashboard(request):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "You do not have permission to access the member workspace.")
        return redirect("dashboard")
    project_query = request.GET.get("q", "").strip()
    status_filter = _parse_status_filter(request)
    memberships = (
        request.user.project_memberships.select_related(
            "project",
            "project__owner",
            "project__template",
        )
        .annotate(member_count=Count("project__memberships", distinct=True))
        .order_by("-joined_at")
    )
    if project_query:
        memberships = memberships.filter(project__name__icontains=project_query)
    memberships = list(memberships)
    progress_map = build_project_progress_map(
        [membership.project_id for membership in memberships]
    )
    for membership in memberships:
        membership.progress = progress_map[membership.project_id]
        membership.progress_state = _project_progress_state(membership.progress)
        membership.template_variant = _template_pill_variant(membership.project.template)
    memberships = _filter_items_by_status(memberships, status_filter)
    assigned_tasks = list(
        TaskAssignment.objects.filter(project_member__user=request.user)
        .select_related(
            "task",
            "task__milestone",
            "task__milestone__phase",
            "task__milestone__phase__project",
            "project_member__project",
        )
        .order_by("task__deadline", "task__created_at")
    )
    return render(
        request,
        "dashboard/member.html",
        {
            "memberships": memberships,
            "project_query": project_query,
            "status_filter": status_filter,
            "assigned_tasks": assigned_tasks,
            "task_status_choices": Task.Status.choices,
            "workspace_overview": _build_member_overview(request.user, assigned_tasks),
        },
    )
