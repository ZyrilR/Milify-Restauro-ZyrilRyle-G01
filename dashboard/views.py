from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from projects.models import Project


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
    projects = (
        Project.objects.filter(owner=request.user)
        .select_related("owner")
        .order_by("-updated_at")
    )
    return render(request, "dashboard/owner.html", {"projects": projects})


@login_required
def member_dashboard(request):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "You do not have permission to access the member workspace.")
        return redirect("dashboard")
    memberships = request.user.project_memberships.select_related(
        "project",
        "project__owner",
    ).order_by("-joined_at")
    return render(request, "dashboard/member.html", {"memberships": memberships})
