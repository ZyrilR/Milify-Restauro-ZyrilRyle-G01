import json
import secrets
import string

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    MemberTaskStatusForm,
    MilestoneForm,
    ProjectCreateForm,
    ProjectForm,
    ProjectInviteCodeForm,
    ProjectPhaseForm,
    ProjectUsernameInviteForm,
    TaskFilterForm,
    TaskForm,
)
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
)
from .progress import build_project_progress_map, build_project_report

INVITE_CODE_MAX_ATTEMPTS = 5
INVITE_CODE_LOCKOUT_SECONDS = 300
INVITE_CODE_GENERATION_RETRIES = 10


def _invite_code_attempts_key(user_id):
    return f"milify:invite_code_attempts:{user_id}"


def _record_failed_invite_code_attempt(user_id):
    key = _invite_code_attempts_key(user_id)
    attempts = cache.get(key, 0) + 1
    cache.set(key, attempts, timeout=INVITE_CODE_LOCKOUT_SECONDS)
    return attempts


def _create_notification(
    recipient,
    category,
    message,
    *,
    actor=None,
    project=None,
    target_url="",
):
    if recipient is None or (actor is not None and recipient.pk == actor.pk):
        return None
    return Notification.objects.create(
        recipient=recipient,
        actor=actor,
        project=project,
        category=category,
        message=message[:255],
        target_url=target_url[:255],
    )


def get_templates_for_picker():
    return (
        ProjectTemplate.objects.prefetch_related("phases__milestones__tasks")
        .annotate(
            phase_count=Count("phases", distinct=True),
            milestone_count=Count("phases__milestones", distinct=True),
            task_count=Count("phases__milestones__tasks", distinct=True),
        )
        .order_by("name")
    )


@login_required
def owner_create_project(request):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "Only project owners can create projects.")
        return redirect("dashboard")

    if request.method == "POST":
        form = ProjectCreateForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                project = form.save(commit=False)
                project.owner = request.user
                project.save()
                if project.template is not None:
                    template_phases = project.template.phases.prefetch_related(
                        "milestones__tasks"
                    )
                    for template_phase in template_phases:
                        phase = ProjectPhase.objects.create(
                            project=project,
                            name=template_phase.name,
                            description=template_phase.description,
                            sequence_order=template_phase.sequence_order,
                        )
                        for template_milestone in template_phase.milestones.all():
                            milestone = Milestone.objects.create(
                                phase=phase,
                                name=template_milestone.name,
                                description=template_milestone.description,
                                status=Milestone.Status.NOT_STARTED,
                            )
                            for template_task in template_milestone.tasks.all():
                                Task.objects.create(
                                    milestone=milestone,
                                    title=template_task.title,
                                    description=template_task.description,
                                    priority=template_task.priority,
                                    status=Task.Status.TO_DO,
                                )
            messages.success(request, "Project created successfully.")
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = ProjectCreateForm()

    templates = get_templates_for_picker()
    return render(
        request,
        "projects/project_form.html",
        {"form": form, "templates": templates},
    )


def _owned_project(request, pk):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "Only project owners can manage projects.")
        return None
    return get_object_or_404(
        Project.objects.select_related("owner", "template"),
        pk=pk,
        owner=request.user,
    )


def _filter_project_tasks(request, project):
    filter_keys = ("q", "status", "priority", "milestone", "assignee", "deadline")
    has_active_filters = any(request.GET.get(key, "").strip() for key in filter_keys)
    filter_form = TaskFilterForm(
        request.GET if has_active_filters else None,
        project=project,
    )
    filtered_tasks = []
    if has_active_filters and filter_form.is_valid():
        tasks = (
            Task.objects.filter(milestone__phase__project=project)
            .select_related("milestone", "milestone__phase")
            .prefetch_related("assignments__project_member__user")
        )
        q = filter_form.cleaned_data.get("q", "").strip()
        if q:
            tasks = tasks.filter(title__icontains=q)
        status = filter_form.cleaned_data.get("status")
        if status:
            tasks = tasks.filter(status=status)
        priority = filter_form.cleaned_data.get("priority")
        if priority:
            tasks = tasks.filter(priority=priority)
        milestone = filter_form.cleaned_data.get("milestone")
        if milestone:
            tasks = tasks.filter(milestone=milestone)
        assignee = filter_form.cleaned_data.get("assignee")
        if assignee == "unassigned":
            tasks = tasks.filter(assignments__isnull=True)
        elif assignee:
            tasks = tasks.filter(assignments__project_member_id=int(assignee)).distinct()
        deadline = filter_form.cleaned_data.get("deadline")
        today = timezone.localdate()
        if deadline == "overdue":
            tasks = tasks.filter(deadline__lt=today).exclude(status=Task.Status.COMPLETED)
        elif deadline == "upcoming":
            tasks = tasks.filter(deadline__gte=today).exclude(
                status=Task.Status.COMPLETED
            )
        elif deadline == "no_deadline":
            tasks = tasks.filter(deadline__isnull=True)
        filtered_tasks = list(
            tasks.order_by(
                "milestone__phase__sequence_order",
                "milestone__created_at",
                "created_at",
                "task_id",
            )
        )
    return filter_form, filtered_tasks, has_active_filters


def _attach_phase_task_counts(phases):
    phases_list = list(phases)
    for phase in phases_list:
        total = 0
        completed = 0
        for milestone in phase.milestones.all():
            for task in milestone.tasks.all():
                total += 1
                if task.status == Task.Status.COMPLETED:
                    completed += 1
        phase.total_tasks_count = total
        phase.completed_tasks_count = completed
    return phases_list


@login_required
def owner_project_detail(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")
    phases = _attach_phase_task_counts(
        project.phases.prefetch_related(
            "milestones__tasks__assignments__project_member__user"
        )
    )
    memberships = project.memberships.select_related("user").order_by("joined_at")
    pending_invitations = project.invitations.filter(
        status=ProjectInvitation.Status.PENDING
    ).select_related("invitee")
    task_filter_form, filtered_tasks, has_active_filters = _filter_project_tasks(
        request, project
    )
    progress = build_project_progress_map([project.pk])[project.pk]
    return render(
        request,
        "projects/project_detail.html",
        {
            "project": project,
            "phases": phases,
            "memberships": memberships,
            "username_invite_form": ProjectUsernameInviteForm(),
            "pending_invitations": pending_invitations,
            "task_filter_form": task_filter_form,
            "filtered_tasks": filtered_tasks,
            "has_active_filters": has_active_filters,
            "progress": progress,
        },
    )


@login_required
def owner_edit_project(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")

    if request.method == "POST":
        form = ProjectForm(request.POST, instance=project)
        if form.is_valid():
            form.save()
            messages.success(request, "Project updated successfully.")
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = ProjectForm(instance=project)

    return render(
        request,
        "projects/project_form.html",
        {"form": form, "project": project},
    )


@login_required
def owner_delete_project(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")

    if request.method == "POST":
        project.delete()
        messages.success(request, "Project deleted successfully.")
        return redirect("owner_dashboard")

    return render(
        request,
        "projects/project_confirm_delete.html",
        {"project": project},
    )


@login_required
@require_POST
def owner_invite_by_username(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")

    form = ProjectUsernameInviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid username.")
        return redirect("owner_project_detail", pk=project.pk)

    User = get_user_model()
    invitee = User.objects.filter(
        username__iexact=form.cleaned_data["username"]
    ).first()
    if invitee is None:
        messages.error(request, "No Milify user was found with that username.")
    elif invitee.pk == project.owner_id:
        messages.error(request, "You cannot invite yourself to your own project.")
    elif invitee.role != invitee.Role.MEMBER:
        messages.error(request, "Only member accounts can be invited to a project.")
    elif ProjectMember.objects.filter(project=project, user=invitee).exists():
        messages.error(request, "That user is already a project member.")
    elif ProjectInvitation.objects.filter(
        project=project,
        invitee=invitee,
        status=ProjectInvitation.Status.PENDING,
    ).exists():
        messages.error(request, "That user already has a pending invitation.")
    else:
        try:
            with transaction.atomic():
                ProjectInvitation.objects.create(
                    project=project,
                    invited_by=request.user,
                    invitee=invitee,
                )
        except (IntegrityError, ValidationError):
            messages.error(
                request,
                "Could not send invitation because this user is already a member or has a pending invitation.",
            )
        else:
            messages.success(
                request,
                f"Invitation sent to @{invitee.username}. They must accept it to join.",
            )

    return redirect("owner_project_detail", pk=project.pk)


@login_required
@require_POST
def owner_generate_invite_code(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")

    alphabet = string.ascii_uppercase + string.digits
    previous_code = project.invite_code
    saved = False

    for _ in range(INVITE_CODE_GENERATION_RETRIES):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if code == previous_code:
            continue
        try:
            with transaction.atomic():
                project.invite_code = code
                project.save(update_fields=["invite_code"])
            saved = True
            break
        except IntegrityError:
            continue

    if saved:
        messages.success(request, "A new six-character invite code is ready to share.")
    else:
        messages.error(
            request,
            "Unable to generate a unique invite code right now. Please try again.",
        )
    return redirect("owner_project_detail", pk=project.pk)


@login_required
def member_join_project(request):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can join projects using an invite code.")
        return redirect("dashboard")

    if request.method == "POST":
        attempts_key = _invite_code_attempts_key(request.user.pk)
        if cache.get(attempts_key, 0) >= INVITE_CODE_MAX_ATTEMPTS:
            messages.error(
                request,
                "Too many invalid invite code attempts. Please try again in 5 minutes.",
            )
            return render(
                request,
                "projects/member_join_project.html",
                {"form": ProjectInviteCodeForm()},
            )

        form = ProjectInviteCodeForm(request.POST)
        if form.is_valid():
            project = Project.objects.filter(
                invite_code=form.cleaned_data["code"]
            ).select_related("owner").first()
            if project is None:
                attempts = _record_failed_invite_code_attempt(request.user.pk)
                if attempts >= INVITE_CODE_MAX_ATTEMPTS:
                    messages.error(
                        request,
                        "That invite code is invalid. Too many failed attempts; please try again in 5 minutes.",
                    )
                else:
                    messages.error(request, "That invite code is invalid.")
            elif project.owner_id == request.user.pk:
                messages.error(request, "You cannot join your own project.")
            elif ProjectMember.objects.filter(project=project, user=request.user).exists():
                cache.delete(attempts_key)
                messages.error(request, "You are already a member of that project.")
            elif ProjectInvitation.objects.filter(
                project=project,
                invitee=request.user,
                status=ProjectInvitation.Status.PENDING,
            ).exists():
                cache.delete(attempts_key)
                messages.error(request, "You already have a pending invitation for that project.")
            else:
                try:
                    with transaction.atomic():
                        ProjectInvitation.objects.create(
                            project=project,
                            invited_by=project.owner,
                            invitee=request.user,
                        )
                except (IntegrityError, ValidationError):
                    messages.error(
                        request,
                        "You already have a pending invitation or membership for that project.",
                    )
                else:
                    cache.delete(attempts_key)
                    messages.success(
                        request,
                        f"Invitation found for {project.name}. Review it on your invitations page.",
                    )
                    return redirect("member_invitations")
        else:
            attempts = _record_failed_invite_code_attempt(request.user.pk)
            if attempts >= INVITE_CODE_MAX_ATTEMPTS:
                messages.error(
                    request,
                    "Too many invalid invite code attempts. Please try again in 5 minutes.",
                )
            else:
                messages.error(request, "Enter a valid six-character invite code.")
    else:
        form = ProjectInviteCodeForm()

    return render(request, "projects/member_join_project.html", {"form": form})


@login_required
def member_invitations(request):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can view pending invitations.")
        return redirect("dashboard")

    pending_invitations = ProjectInvitation.objects.filter(
        invitee=request.user,
        status=ProjectInvitation.Status.PENDING,
    ).select_related("project", "invited_by").order_by("-created_at")
    notifications_qs = Notification.objects.filter(recipient=request.user)
    notifications = notifications_qs.select_related("actor", "project")[:25]
    unread_notifications_count = notifications_qs.filter(is_read=False).count()
    return render(
        request,
        "projects/member_invitations.html",
        {
            "pending_invitations": pending_invitations,
            "notifications": notifications,
            "unread_notifications_count": unread_notifications_count,
        },
    )


@login_required
@require_POST
def respond_to_invitation(request, pk, response):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can respond to invitations.")
        return redirect("dashboard")

    if response not in ("accept", "decline"):
        messages.error(request, "Invalid invitation action.")
        return redirect("member_invitations")

    with transaction.atomic():
        invitation = get_object_or_404(
            ProjectInvitation.objects.select_for_update().select_related(
                "project", "project__owner"
            ),
            pk=pk,
            invitee=request.user,
            status=ProjectInvitation.Status.PENDING,
        )
        if response == "accept":
            ProjectMember.objects.get_or_create(
                project=invitation.project,
                user=request.user,
            )
            invitation.status = ProjectInvitation.Status.ACCEPTED
            message = f"You joined {invitation.project.name}."
            notif_category = Notification.Category.INVITATION_ACCEPTED
            notif_message = (
                f'@{request.user.username} accepted your invitation to "{invitation.project.name}".'
            )
        else:
            invitation.status = ProjectInvitation.Status.DECLINED
            message = f"You declined the invitation to {invitation.project.name}."
            notif_category = Notification.Category.INVITATION_DECLINED
            notif_message = (
                f'@{request.user.username} declined your invitation to "{invitation.project.name}".'
            )
        invitation.responded_at = timezone.now()
        invitation.save(update_fields=["status", "responded_at"])
        _create_notification(
            recipient=invitation.project.owner,
            actor=request.user,
            project=invitation.project,
            category=notif_category,
            message=notif_message,
            target_url=reverse("owner_project_detail", args=[invitation.project_id]),
        )

    messages.success(request, message)
    if response == "accept":
        return redirect("member_dashboard")
    return redirect("member_invitations")


@login_required
def owner_create_phase(request, project_pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    if request.method == "POST":
        form = ProjectPhaseForm(request.POST, project=project)
        if form.is_valid():
            phase = form.save(commit=False)
            phase.project = project
            phase.save()
            messages.success(request, "Phase added successfully.")
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = ProjectPhaseForm(project=project)

    return render(
        request,
        "projects/phase_form.html",
        {"form": form, "project": project},
    )


@login_required
def owner_phase_detail(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    phase = get_object_or_404(
        ProjectPhase.objects.prefetch_related(
            "milestones__tasks__assignments__project_member__user"
        ),
        pk=pk,
        project=project,
    )
    memberships = project.memberships.select_related("user").order_by("user__username")
    return render(
        request,
        "projects/phase_detail.html",
        {
            "project": project,
            "phase": phase,
            "memberships": memberships,
            "milestone_status_choices": Milestone.Status.choices,
            "task_priority_choices": Task.Priority.choices,
            "task_status_choices": Task.Status.choices,
        },
    )


@login_required
@require_POST
def owner_reorder_phases(request, project_pk):
    if request.user.role != request.user.Role.OWNER:
        return JsonResponse(
            {"error": "Only project owners can reorder phases."},
            status=403,
        )

    project = get_object_or_404(Project, pk=project_pk, owner=request.user)
    raw_ids = None
    if request.content_type == "application/json":
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid JSON payload."}, status=400)
        if isinstance(payload, dict):
            raw_ids = payload.get("phase_ids")
    else:
        raw_ids = request.POST.getlist("phase_ids")

    if not isinstance(raw_ids, list):
        return JsonResponse({"error": "phase_ids must be a list."}, status=400)

    try:
        phase_ids = [int(pid) for pid in raw_ids]
    except (TypeError, ValueError):
        return JsonResponse({"error": "phase_ids must contain integers."}, status=400)

    existing_ids = list(project.phases.values_list("phase_id", flat=True))
    if len(phase_ids) != len(existing_ids) or set(phase_ids) != set(existing_ids):
        return JsonResponse(
            {"error": "phase_ids must include every phase in this project exactly once."},
            status=400,
        )

    with transaction.atomic():
        for idx, pid in enumerate(phase_ids, start=1):
            ProjectPhase.objects.filter(pk=pid, project=project).update(
                sequence_order=100000 + idx
            )
        for idx, pid in enumerate(phase_ids, start=1):
            ProjectPhase.objects.filter(pk=pid, project=project).update(
                sequence_order=idx
            )

    return JsonResponse({"ok": True, "order": phase_ids})


@login_required
def owner_edit_phase(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    phase = get_object_or_404(ProjectPhase, pk=pk, project=project)
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        form = ProjectPhaseForm(request.POST, instance=phase, project=project)
        if form.is_valid():
            form.save()
            messages.success(request, "Phase updated successfully.")
            if next_target == "phase":
                return redirect("owner_phase_detail", project_pk=project.pk, pk=phase.pk)
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = ProjectPhaseForm(instance=phase, project=project)

    return render(
        request,
        "projects/phase_form.html",
        {
            "form": form,
            "project": project,
            "phase": phase,
            "next_target": next_target,
        },
    )


@login_required
def owner_delete_phase(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    phase = get_object_or_404(ProjectPhase, pk=pk, project=project)
    if request.method == "POST":
        phase.delete()
        messages.success(request, "Phase deleted successfully.")
        return redirect("owner_project_detail", pk=project.pk)

    return render(
        request,
        "projects/phase_confirm_delete.html",
        {"project": project, "phase": phase},
    )


@login_required
def owner_create_milestone(request, project_pk, phase_pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    phase = get_object_or_404(ProjectPhase, pk=phase_pk, project=project)
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        form = MilestoneForm(request.POST)
        if form.is_valid():
            milestone = form.save(commit=False)
            milestone.phase = phase
            milestone.save()
            messages.success(request, "Milestone added successfully.")
            if next_target == "phase":
                return redirect("owner_phase_detail", project_pk=project.pk, pk=phase.pk)
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = MilestoneForm()

    return render(
        request,
        "projects/milestone_form.html",
        {
            "form": form,
            "project": project,
            "phase": phase,
            "next_target": next_target,
        },
    )


@login_required
def owner_edit_milestone(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    milestone = get_object_or_404(
        Milestone.objects.select_related("phase"),
        pk=pk,
        phase__project=project,
    )
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        form = MilestoneForm(request.POST, instance=milestone)
        if form.is_valid():
            form.save()
            messages.success(request, "Milestone updated successfully.")
            if next_target == "phase":
                return redirect(
                    "owner_phase_detail",
                    project_pk=project.pk,
                    pk=milestone.phase_id,
                )
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = MilestoneForm(instance=milestone)

    return render(
        request,
        "projects/milestone_form.html",
        {
            "form": form,
            "project": project,
            "phase": milestone.phase,
            "milestone": milestone,
            "next_target": next_target,
        },
    )


@login_required
def owner_delete_milestone(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    milestone = get_object_or_404(
        Milestone.objects.select_related("phase"),
        pk=pk,
        phase__project=project,
    )
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        phase_id = milestone.phase_id
        milestone.delete()
        messages.success(request, "Milestone deleted successfully.")
        if next_target == "phase":
            return redirect("owner_phase_detail", project_pk=project.pk, pk=phase_id)
        return redirect("owner_project_detail", pk=project.pk)

    return render(
        request,
        "projects/milestone_confirm_delete.html",
        {"project": project, "milestone": milestone, "next_target": next_target},
    )


@login_required
@require_POST
def owner_remove_member(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    membership = get_object_or_404(
        ProjectMember.objects.select_related("user"),
        pk=pk,
        project=project,
    )
    removed_user = membership.user
    username = removed_user.username
    with transaction.atomic():
        membership.delete()
        _create_notification(
            recipient=removed_user,
            actor=request.user,
            project=project,
            category=Notification.Category.MEMBER_REMOVED,
            message=f'You were removed from "{project.name}".',
        )
    messages.success(request, f"Removed @{username} from the project.")
    return redirect("owner_project_detail", pk=project.pk)


@login_required
@require_POST
def owner_cancel_invitation(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    invitation = get_object_or_404(
        ProjectInvitation.objects.select_related("invitee"),
        pk=pk,
        project=project,
        status=ProjectInvitation.Status.PENDING,
    )
    username = invitation.invitee.username
    invitation.delete()
    messages.success(request, f"Canceled invitation for @{username}.")
    return redirect("owner_project_detail", pk=project.pk)


@login_required
def member_project_detail(request, pk):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can view joined projects.")
        return redirect("dashboard")

    membership = get_object_or_404(
        ProjectMember.objects.select_related("project", "project__owner", "project__template"),
        project_id=pk,
        user=request.user,
    )
    project = membership.project
    phases = _attach_phase_task_counts(
        project.phases.prefetch_related(
            "milestones__tasks__assignments__project_member__user"
        )
    )
    memberships = project.memberships.select_related("user").order_by("joined_at")
    assigned_task_ids = set(
        TaskAssignment.objects.filter(project_member=membership).values_list(
            "task_id", flat=True
        )
    )
    task_filter_form, filtered_tasks, has_active_filters = _filter_project_tasks(
        request, project
    )
    progress = build_project_progress_map([project.pk])[project.pk]
    return render(
        request,
        "projects/member_project_detail.html",
        {
            "project": project,
            "membership": membership,
            "phases": phases,
            "memberships": memberships,
            "assigned_task_ids": assigned_task_ids,
            "task_status_choices": Task.Status.choices,
            "task_filter_form": task_filter_form,
            "filtered_tasks": filtered_tasks,
            "has_active_filters": has_active_filters,
            "progress": progress,
        },
    )


@login_required
def member_phase_detail(request, project_pk, pk):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can view joined projects.")
        return redirect("dashboard")

    membership = get_object_or_404(
        ProjectMember.objects.select_related("project", "project__owner"),
        project_id=project_pk,
        user=request.user,
    )
    phase = get_object_or_404(
        ProjectPhase.objects.prefetch_related(
            "milestones__tasks__assignments__project_member__user"
        ),
        pk=pk,
        project=membership.project,
    )
    assigned_task_ids = set(
        TaskAssignment.objects.filter(project_member=membership).values_list(
            "task_id", flat=True
        )
    )
    return render(
        request,
        "projects/member_phase_detail.html",
        {
            "project": membership.project,
            "membership": membership,
            "phase": phase,
            "assigned_task_ids": assigned_task_ids,
            "task_status_choices": Task.Status.choices,
        },
    )


@login_required
def owner_create_task(request, project_pk, milestone_pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    milestone = get_object_or_404(
        Milestone.objects.select_related("phase"),
        pk=milestone_pk,
        phase__project=project,
    )
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        form = TaskForm(request.POST, project=project)
        if form.is_valid():
            with transaction.atomic():
                task = form.save(commit=False)
                task.milestone = milestone
                task.save()
                form.save_assignments(task)
                phase_url = reverse(
                    "member_phase_detail", args=[project.pk, milestone.phase_id]
                )
                for task_assignment in task.assignments.select_related(
                    "project_member__user"
                ):
                    _create_notification(
                        recipient=task_assignment.project_member.user,
                        actor=request.user,
                        project=project,
                        category=Notification.Category.TASK_ASSIGNED,
                        message=(
                            f'@{request.user.username} assigned you to "{task.title}" in {project.name}.'
                        ),
                        target_url=phase_url,
                    )
            messages.success(request, "Task added successfully.")
            if next_target == "phase":
                return redirect(
                    "owner_phase_detail",
                    project_pk=project.pk,
                    pk=milestone.phase_id,
                )
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = TaskForm(project=project)

    return render(
        request,
        "projects/task_form.html",
        {
            "form": form,
            "project": project,
            "milestone": milestone,
            "next_target": next_target,
        },
    )


@login_required
def owner_edit_task(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    task = get_object_or_404(
        Task.objects.select_related("milestone", "milestone__phase"),
        pk=pk,
        milestone__phase__project=project,
    )
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        form = TaskForm(request.POST, instance=task, project=project)
        if form.is_valid():
            with transaction.atomic():
                previous_assignee_ids = set(
                    task.assignments.values_list("project_member__user_id", flat=True)
                )
                form.save()
                form.save_assignments(task)
                phase_url = reverse(
                    "member_phase_detail", args=[project.pk, task.milestone.phase_id]
                )
                new_assignments = task.assignments.exclude(
                    project_member__user_id__in=previous_assignee_ids
                ).select_related("project_member__user")
                for task_assignment in new_assignments:
                    _create_notification(
                        recipient=task_assignment.project_member.user,
                        actor=request.user,
                        project=project,
                        category=Notification.Category.TASK_ASSIGNED,
                        message=(
                            f'@{request.user.username} assigned you to "{task.title}" in {project.name}.'
                        ),
                        target_url=phase_url,
                    )
            messages.success(request, "Task updated successfully.")
            if next_target == "phase":
                return redirect(
                    "owner_phase_detail",
                    project_pk=project.pk,
                    pk=task.milestone.phase_id,
                )
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = TaskForm(instance=task, project=project)

    return render(
        request,
        "projects/task_form.html",
        {
            "form": form,
            "project": project,
            "milestone": task.milestone,
            "task": task,
            "next_target": next_target,
        },
    )


@login_required
def owner_delete_task(request, project_pk, pk):
    project = _owned_project(request, project_pk)
    if project is None:
        return redirect("dashboard")

    task = get_object_or_404(
        Task.objects.select_related("milestone", "milestone__phase"),
        pk=pk,
        milestone__phase__project=project,
    )
    next_target = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        phase_id = task.milestone.phase_id
        task.delete()
        messages.success(request, "Task deleted successfully.")
        if next_target == "phase":
            return redirect("owner_phase_detail", project_pk=project.pk, pk=phase_id)
        return redirect("owner_project_detail", pk=project.pk)

    return render(
        request,
        "projects/task_confirm_delete.html",
        {"project": project, "task": task, "next_target": next_target},
    )


@login_required
@require_POST
def member_update_task_status(request, pk):
    if request.user.role != request.user.Role.MEMBER:
        messages.error(request, "Only project members can update assigned task statuses.")
        return redirect("dashboard")

    assignment = get_object_or_404(
        TaskAssignment.objects.select_related(
            "task",
            "task__milestone",
            "project_member",
            "project_member__project",
            "project_member__project__owner",
        ),
        task_id=pk,
        project_member__user=request.user,
    )
    previous_status = assignment.task.status
    form = MemberTaskStatusForm(request.POST, instance=assignment.task)
    if form.is_valid():
        with transaction.atomic():
            form.save()
            if assignment.task.status != previous_status:
                project = assignment.project_member.project
                if assignment.task.status == Task.Status.COMPLETED:
                    notif_category = Notification.Category.TASK_COMPLETED
                    notif_message = (
                        f'@{request.user.username} completed "{assignment.task.title}" in {project.name}.'
                    )
                else:
                    notif_category = Notification.Category.TASK_STATUS_UPDATED
                    notif_message = (
                        f'@{request.user.username} updated "{assignment.task.title}" to '
                        f"{assignment.task.get_status_display()} in {project.name}."
                    )
                _create_notification(
                    recipient=project.owner,
                    actor=request.user,
                    project=project,
                    category=notif_category,
                    message=notif_message,
                    target_url=reverse(
                        "owner_phase_detail",
                        args=[project.pk, assignment.task.milestone.phase_id],
                    ),
                )
        messages.success(
            request,
            f'Updated "{assignment.task.title}" status to {assignment.task.get_status_display()}.',
        )
    else:
        messages.error(request, "Choose a valid task status.")

    next_target = request.POST.get("next")
    if next_target == "dashboard":
        return redirect("member_dashboard")
    if next_target == "phase":
        return redirect(
            "member_phase_detail",
            project_pk=assignment.project_member.project_id,
            pk=assignment.task.milestone.phase_id,
        )
    return redirect("member_project_detail", pk=assignment.project_member.project_id)


@login_required
def project_progress_report(request, pk):
    if request.user.role == request.user.Role.OWNER:
        project = get_object_or_404(
            Project.objects.select_related("owner", "template"),
            pk=pk,
            owner=request.user,
        )
        back_url = "owner_project_detail"
    else:
        membership = get_object_or_404(
            ProjectMember.objects.select_related(
                "project",
                "project__owner",
                "project__template",
            ),
            project_id=pk,
            user=request.user,
        )
        project = membership.project
        back_url = "member_project_detail"

    report = build_project_report(project)
    return render(
        request,
        "projects/project_report.html",
        {
            "project": project,
            "report": report,
            "back_url": back_url,
        },
    )


@login_required
def owner_inbox(request):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "Only project owners can view the owner inbox.")
        return redirect("dashboard")

    pending_invitations = (
        ProjectInvitation.objects.filter(
            project__owner=request.user,
            status=ProjectInvitation.Status.PENDING,
        )
        .select_related("project", "invitee")
        .order_by("-created_at")
    )
    recent_completed_tasks = (
        Task.objects.filter(
            milestone__phase__project__owner=request.user,
            status=Task.Status.COMPLETED,
        )
        .select_related(
            "milestone",
            "milestone__phase",
            "milestone__phase__project",
        )
        .prefetch_related("assignments__project_member__user")
        .order_by("-updated_at")[:15]
    )
    notifications_qs = Notification.objects.filter(recipient=request.user)
    notifications = notifications_qs.select_related("actor", "project")[:25]
    unread_notifications_count = notifications_qs.filter(is_read=False).count()
    return render(
        request,
        "projects/owner_inbox.html",
        {
            "pending_invitations": pending_invitations,
            "recent_completed_tasks": recent_completed_tasks,
            "notifications": notifications,
            "unread_notifications_count": unread_notifications_count,
        },
    )


def _inbox_redirect(user):
    if user.role == user.Role.OWNER:
        return redirect("owner_inbox")
    return redirect("member_invitations")


@login_required
@require_POST
def mark_notification_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])
    return _inbox_redirect(request.user)


@login_required
@require_POST
def mark_all_notifications_read(request):
    updated = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).update(is_read=True, read_at=timezone.now())
    if updated > 0:
        messages.success(request, "All notifications marked as read.")
    return _inbox_redirect(request.user)
