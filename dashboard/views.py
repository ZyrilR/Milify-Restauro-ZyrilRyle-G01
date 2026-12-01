from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from projects.models import Project, Task, TaskAssignment
from projects.progress import build_project_progress_map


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
    projects = (
        Project.objects.filter(owner=request.user)
        .select_related("owner")
        .order_by("-updated_at")
    )
    if project_query:
        projects = projects.filter(name__icontains=project_query)
    projects = list(projects)
    progress_map = build_project_progress_map([project.pk for project in projects])
    for project in projects:
        project.progress = progress_map[project.pk]
    return render(
        request,
        "dashboard/owner.html",
        {"projects": projects, "project_query": project_query},
    )


@login_required
def member_dashboard(request):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "You do not have permission to access the member workspace.")
        return redirect("dashboard")
    project_query = request.GET.get("q", "").strip()
    memberships = request.user.project_memberships.select_related(
        "project",
        "project__owner",
    ).order_by("-joined_at")
    if project_query:
        memberships = memberships.filter(project__name__icontains=project_query)
    memberships = list(memberships)
    progress_map = build_project_progress_map(
        [membership.project_id for membership in memberships]
    )
    for membership in memberships:
        membership.progress = progress_map[membership.project_id]
    assigned_tasks = (
        TaskAssignment.objects.filter(project_member__user=request.user)
        .select_related(
            "task",
            "task__milestone",
            "task__milestone__phase",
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
            "assigned_tasks": assigned_tasks,
            "task_status_choices": Task.Status.choices,
        },
    )
