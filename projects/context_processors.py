from .models import Notification, Project, ProjectInvitation

PROJECT_DETAIL_PK_ROUTES = {
    "owner_project_detail",
    "owner_edit_project",
    "owner_delete_project",
    "member_project_detail",
    "project_progress_report",
}


def workspace_navigation(request):
    """Provide role-scoped sidebar projects and inbox count for authenticated pages."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}

    resolver_match = getattr(request, "resolver_match", None)
    url_name = resolver_match.url_name if resolver_match else ""
    active_project_id = None
    if resolver_match:
        raw_project_id = resolver_match.kwargs.get("project_pk")
        if raw_project_id is None and url_name in PROJECT_DETAIL_PK_ROUTES:
            raw_project_id = resolver_match.kwargs.get("pk")
        if raw_project_id is not None:
            try:
                active_project_id = int(raw_project_id)
            except (TypeError, ValueError):
                active_project_id = None

    query = request.GET.get("q", "").strip()
    unread_notifications_count = Notification.objects.filter(
        recipient=user,
        is_read=False,
    ).count()

    if user.role == user.Role.OWNER:
        projects_qs = (
            Project.objects.filter(owner=user)
            .only("project_id", "name")
            .order_by("-updated_at")
        )
        if url_name == "owner_dashboard" and query:
            projects_qs = projects_qs.filter(name__icontains=query)
        nav_projects = list(projects_qs[:25])
        nav_project_url_name = "owner_project_detail"
        pending_invitations_count = 0
    else:
        projects_qs = (
            Project.objects.filter(memberships__user=user)
            .only("project_id", "name")
            .order_by("-memberships__joined_at")
        )
        if url_name == "member_dashboard" and query:
            projects_qs = projects_qs.filter(name__icontains=query)
        nav_projects = list(projects_qs[:25])
        nav_project_url_name = "member_project_detail"
        pending_invitations_count = ProjectInvitation.objects.filter(
            invitee=user,
            status=ProjectInvitation.Status.PENDING,
        ).count()

    inbox_badge_count = pending_invitations_count + unread_notifications_count

    return {
        "nav_projects": nav_projects,
        "nav_project_url_name": nav_project_url_name,
        "active_project_id": active_project_id,
        "pending_invitations_count": pending_invitations_count,
        "unread_notifications_count": unread_notifications_count,
        "inbox_badge_count": inbox_badge_count,
        "current_url_name": url_name,
    }
