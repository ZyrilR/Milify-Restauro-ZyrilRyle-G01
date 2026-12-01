from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from projects.models import Project, Task, TaskAssignment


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
