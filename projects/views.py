import secrets
import string

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import ProjectForm, ProjectInviteCodeForm, ProjectUsernameInviteForm
from .models import Project, ProjectInvitation, ProjectMember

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


@login_required
def owner_create_project(request):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "Only project owners can create projects.")
        return redirect("dashboard")

    if request.method == "POST":
        form = ProjectForm(request.POST)
        if form.is_valid():
            project = form.save(commit=False)
            project.owner = request.user
            project.save()
            messages.success(request, "Project created successfully.")
            return redirect("owner_project_detail", pk=project.pk)
    else:
        form = ProjectForm()

    return render(request, "projects/project_form.html", {"form": form})


def _owned_project(request, pk):
    if request.user.role != request.user.Role.OWNER:
        messages.error(request, "Only project owners can manage projects.")
        return None
    return get_object_or_404(
        Project.objects.select_related("owner"),
        pk=pk,
        owner=request.user,
    )


@login_required
def owner_project_detail(request, pk):
    project = _owned_project(request, pk)
    if project is None:
        return redirect("dashboard")
    pending_invitations = project.invitations.filter(
        status=ProjectInvitation.Status.PENDING
    ).select_related("invitee")
    return render(
        request,
        "projects/project_detail.html",
        {
            "project": project,
            "username_invite_form": ProjectUsernameInviteForm(),
            "pending_invitations": pending_invitations,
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
    return render(
        request,
        "projects/member_invitations.html",
        {
            "pending_invitations": pending_invitations,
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
            ProjectInvitation.objects.select_for_update().select_related("project"),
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
        else:
            invitation.status = ProjectInvitation.Status.DECLINED
            message = f"You declined the invitation to {invitation.project.name}."
        invitation.responded_at = timezone.now()
        invitation.save(update_fields=["status", "responded_at"])

    messages.success(request, message)
    if response == "accept":
        return redirect("member_dashboard")
    return redirect("member_invitations")
