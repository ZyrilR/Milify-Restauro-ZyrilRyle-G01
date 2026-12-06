import json
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import RestrictedError
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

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


User = get_user_model()


class ProjectModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
            role=User.Role.OWNER,
        )

    def test_project_can_be_created_with_an_existing_owner(self):
        project = Project.objects.create(owner=self.owner, name="Milify project")

        self.assertEqual(project.owner, self.owner)
        self.assertEqual(project.name, "Milify project")

    def test_project_requires_an_owner(self):
        with self.assertRaises(ValidationError):
            Project.objects.create(name="Project without owner")

    def test_user_can_own_multiple_projects(self):
        first = Project.objects.create(owner=self.owner, name="First project")
        second = Project.objects.create(owner=self.owner, name="Second project")

        self.assertEqual(
            set(Project.objects.filter(owner=self.owner).values_list("pk", flat=True)),
            {first.pk, second.pk},
        )

    def test_project_name_cannot_be_blank_or_whitespace(self):
        with self.assertRaises(ValidationError):
            Project.objects.create(owner=self.owner, name="   ")

    def test_deleting_project_owner_is_restricted(self):
        Project.objects.create(owner=self.owner, name="Milify project")

        with self.assertRaises(RestrictedError):
            self.owner.delete()


class ProjectMemberModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="member",
            email="member@example.com",
            full_name="Project Member",
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Project")

    def test_user_can_be_a_member_of_multiple_projects(self):
        another_project = Project.objects.create(owner=self.owner, name="Another project")
        ProjectMember.objects.create(project=self.project, user=self.member)
        ProjectMember.objects.create(project=another_project, user=self.member)

        self.assertEqual(self.member.project_memberships.count(), 2)

    def test_duplicate_membership_is_rejected_by_database_constraint(self):
        ProjectMember.objects.create(project=self.project, user=self.member)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProjectMember.objects.bulk_create(
                    [ProjectMember(project=self.project, user=self.member)]
                )

    def test_project_owner_cannot_be_a_member_of_the_same_project(self):
        with self.assertRaises(ValidationError):
            ProjectMember.objects.create(project=self.project, user=self.owner)

    def test_membership_does_not_change_the_users_account_role(self):
        another_owner = User.objects.create_user(
            username="another-owner",
            email="another-owner@example.com",
            full_name="Another Owner",
            role=User.Role.OWNER,
        )
        another_project = Project.objects.create(
            owner=another_owner,
            name="Another project",
        )
        ProjectMember.objects.create(project=another_project, user=self.owner)

        self.owner.refresh_from_db()
        self.assertEqual(self.owner.role, User.Role.OWNER)

    def test_deleting_project_removes_its_memberships(self):
        membership = ProjectMember.objects.create(project=self.project, user=self.member)

        self.project.delete()

        self.assertFalse(ProjectMember.objects.filter(pk=membership.pk).exists())

    def test_deleting_member_removes_their_memberships(self):
        membership = ProjectMember.objects.create(project=self.project, user=self.member)

        self.member.delete()

        self.assertFalse(ProjectMember.objects.filter(pk=membership.pk).exists())


class ProjectInvitationModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="member",
            email="member@example.com",
            full_name="Project Member",
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Project")

    def test_only_project_owner_can_send_invitation(self):
        with self.assertRaises(ValidationError):
            ProjectInvitation.objects.create(
                project=self.project,
                invited_by=self.member,
                invitee=self.member,
            )

    def test_existing_member_cannot_receive_another_invitation(self):
        ProjectMember.objects.create(project=self.project, user=self.member)

        with self.assertRaises(ValidationError):
            ProjectInvitation.objects.create(
                project=self.project,
                invited_by=self.owner,
                invitee=self.member,
            )


class ProjectCRUDTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="other-owner",
            email="other-owner@example.com",
            full_name="Other Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="member",
            email="member@example.com",
            full_name="Project Member",
            password=self.password,
            role=User.Role.MEMBER,
        )

    def test_owner_can_create_project(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_create_project"),
            {"name": "Milify Website", "description": "A project workspace"},
        )

        project = Project.objects.get(name="Milify Website")
        self.assertEqual(project.owner, self.owner)
        self.assertRedirects(
            response,
            reverse("owner_project_detail", args=[project.pk]),
        )

    def test_blank_project_name_shows_validation_error(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_create_project"),
            {"name": "   ", "description": "No valid name"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Project name cannot be blank.")
        self.assertFalse(Project.objects.exists())

    def test_owner_dashboard_lists_only_owned_projects(self):
        owned = Project.objects.create(owner=self.owner, name="Owned project")
        Project.objects.create(owner=self.other_owner, name="Other project")
        self.client.force_login(self.owner)

        response = self.client.get(reverse("owner_dashboard"))

        self.assertContains(response, owned.name)
        self.assertNotContains(response, "Other project")

    def test_owner_can_view_edit_and_delete_owned_project(self):
        project = Project.objects.create(
            owner=self.owner,
            name="Original name",
            description="Original description",
        )
        self.client.force_login(self.owner)

        detail = self.client.get(reverse("owner_project_detail", args=[project.pk]))
        self.assertContains(detail, "Original name")

        edit = self.client.post(
            reverse("owner_edit_project", args=[project.pk]),
            {"name": "Updated name", "description": "Updated description"},
        )
        self.assertRedirects(
            edit,
            reverse("owner_project_detail", args=[project.pk]),
        )
        project.refresh_from_db()
        self.assertEqual(project.name, "Updated name")

        delete = self.client.post(
            reverse("owner_delete_project", args=[project.pk]),
        )
        self.assertRedirects(delete, reverse("owner_dashboard"))
        self.assertFalse(Project.objects.filter(pk=project.pk).exists())

    def test_owner_cannot_open_another_owner_project(self):
        project = Project.objects.create(owner=self.other_owner, name="Private project")
        self.client.force_login(self.owner)

        for route in (
            "owner_project_detail",
            "owner_edit_project",
            "owner_delete_project",
        ):
            response = self.client.get(reverse(route, args=[project.pk]))
            self.assertEqual(response.status_code, 404)

    def test_member_cannot_open_owner_project_routes(self):
        project = Project.objects.create(owner=self.owner, name="Owner project")
        self.client.force_login(self.member)

        for route in (
            "owner_project_detail",
            "owner_edit_project",
            "owner_delete_project",
        ):
            response = self.client.get(reverse(route, args=[project.pk]))
            self.assertRedirects(
                response,
                reverse("dashboard"),
                fetch_redirect_response=False,
            )

    def test_member_dashboard_lists_only_joined_projects(self):
        joined_project = Project.objects.create(owner=self.owner, name="Joined project")
        ProjectMember.objects.create(project=joined_project, user=self.member)
        Project.objects.create(owner=self.other_owner, name="Not joined project")
        self.client.force_login(self.member)

        response = self.client.get(reverse("member_dashboard"))

        self.assertContains(response, joined_project.name)
        self.assertNotContains(response, "Not joined project")
        self.assertContains(response, "Owner: Project Owner")


class ProjectInvitationFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
            password="MilifySafePass!42",
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="member",
            email="member@example.com",
            full_name="Project Member",
            password="MilifySafePass!42",
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(
            owner=self.owner,
            name="Invitation project",
        )

    def test_owner_can_invite_existing_member_by_username(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_invite_by_username", args=[self.project.pk]),
            {"username": "@member"},
            follow=True,
        )

        invitation = ProjectInvitation.objects.get(
            project=self.project,
            invitee=self.member,
        )
        self.assertEqual(invitation.status, ProjectInvitation.Status.PENDING)
        self.assertEqual(invitation.invited_by, self.owner)
        self.assertFalse(
            ProjectMember.objects.filter(project=self.project, user=self.member).exists()
        )
        self.assertContains(response, "Invitation sent to @member")

    def test_inviting_unknown_username_shows_error(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_invite_by_username", args=[self.project.pk]),
            {"username": "@missing"},
            follow=True,
        )

        self.assertContains(response, "No Milify user was found with that username.")
        self.assertFalse(ProjectInvitation.objects.exists())

    def test_duplicate_pending_invitation_is_not_created(self):
        ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_invite_by_username", args=[self.project.pk]),
            {"username": "member"},
            follow=True,
        )

        self.assertContains(response, "already has a pending invitation")
        self.assertEqual(ProjectInvitation.objects.count(), 1)

    def test_owner_can_generate_six_character_invite_code(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_generate_invite_code", args=[self.project.pk]),
        )

        self.project.refresh_from_db()
        original_code = self.project.invite_code
        self.assertRegex(original_code, r"^[A-Z0-9]{6}$")
        self.client.post(
            reverse("owner_generate_invite_code", args=[self.project.pk]),
        )
        self.project.refresh_from_db()
        self.assertRegex(self.project.invite_code, r"^[A-Z0-9]{6}$")
        self.assertNotEqual(self.project.invite_code, original_code)
        self.assertRedirects(
            response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )

    def test_code_submission_creates_pending_invitation_only(self):
        self.project.invite_code = "AB12CD"
        self.project.save()
        self.client.force_login(self.member)

        response = self.client.post(
            reverse("member_join_project"),
            {"code": "ab12cd"},
        )

        invitation = ProjectInvitation.objects.get(
            project=self.project,
            invitee=self.member,
        )
        self.assertEqual(invitation.status, ProjectInvitation.Status.PENDING)
        self.assertFalse(
            ProjectMember.objects.filter(project=self.project, user=self.member).exists()
        )
        self.assertRedirects(response, reverse("member_invitations"))
        invitation_page = self.client.get(response.url)
        self.assertContains(invitation_page, self.project.name)
        self.assertContains(invitation_page, "Pending invitations")

    def test_pending_invitation_page_shows_only_current_members_invitations(self):
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )
        other_member = User.objects.create_user(
            username="other-member",
            email="other@example.com",
            full_name="Other Member",
            role=User.Role.MEMBER,
        )
        other_project = Project.objects.create(
            owner=self.owner,
            name="Other project",
        )
        ProjectInvitation.objects.create(
            project=other_project,
            invited_by=self.owner,
            invitee=other_member,
        )
        self.client.force_login(self.member)

        response = self.client.get(reverse("member_invitations"))

        self.assertContains(response, self.project.name)
        self.assertNotContains(response, other_project.name)
        self.assertContains(
            response,
            reverse("respond_to_invitation", args=[invitation.pk, "accept"]),
        )

    def test_owner_cannot_access_member_invitations_page(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("member_invitations"))

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

    def test_accepting_invitation_creates_membership(self):
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )
        self.client.force_login(self.member)

        response = self.client.post(
            reverse(
                "respond_to_invitation",
                args=[invitation.pk, "accept"],
            ),
        )

        invitation.refresh_from_db()
        self.assertEqual(invitation.status, ProjectInvitation.Status.ACCEPTED)
        self.assertIsNotNone(invitation.responded_at)
        self.assertTrue(
            ProjectMember.objects.filter(project=self.project, user=self.member).exists()
        )
        self.assertRedirects(response, reverse("member_dashboard"))
        dashboard = self.client.get(response.url)
        self.assertContains(dashboard, self.project.name)
        self.assertContains(dashboard, "Projects you’ve joined")

    def test_declining_invitation_does_not_create_membership(self):
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )
        self.client.force_login(self.member)

        self.client.post(
            reverse(
                "respond_to_invitation",
                args=[invitation.pk, "decline"],
            ),
        )

        invitation.refresh_from_db()
        self.assertEqual(invitation.status, ProjectInvitation.Status.DECLINED)
        self.assertIsNotNone(invitation.responded_at)
        self.assertFalse(
            ProjectMember.objects.filter(project=self.project, user=self.member).exists()
        )

    def test_other_user_cannot_respond_to_invitation(self):
        other_member = User.objects.create_user(
            username="other-member",
            email="other@example.com",
            full_name="Other Member",
            role=User.Role.MEMBER,
        )
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )
        self.client.force_login(other_member)

        response = self.client.post(
            reverse(
                "respond_to_invitation",
                args=[invitation.pk, "accept"],
            ),
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            ProjectMember.objects.filter(
                project=self.project,
                user__in=[self.member, other_member],
            ).exists()
        )

    def test_invite_endpoints_require_project_owner(self):
        self.client.force_login(self.member)

        for route in ("owner_invite_by_username", "owner_generate_invite_code"):
            response = self.client.post(
                reverse(route, args=[self.project.pk]),
            )
            self.assertRedirects(
                response,
                reverse("dashboard"),
                fetch_redirect_response=False,
            )

    def test_invalid_code_shows_error(self):
        self.client.force_login(self.member)

        response = self.client.post(
            reverse("member_join_project"),
            {"code": "BAD123"},
            follow=True,
        )

        self.assertContains(response, "That invite code is invalid.")
        self.assertFalse(ProjectInvitation.objects.exists())


class ProjectHardeningTests(TestCase):
    def setUp(self):
        cache.clear()
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="hardening-owner",
            email="hardening-owner@example.com",
            full_name="Hardening Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="hardening-other-owner",
            email="hardening-other-owner@example.com",
            full_name="Other Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="hardening-member",
            email="hardening-member@example.com",
            full_name="Hardening Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(
            owner=self.owner,
            name="Core Project",
            description="Initial description",
            invite_code="ZX98CV",
        )
        self.invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.member,
        )

    def tearDown(self):
        cache.clear()

    def test_all_core_project_views_require_login(self):
        routes = [
            ("get", reverse("owner_create_project")),
            ("get", reverse("owner_project_detail", args=[self.project.pk])),
            ("get", reverse("owner_edit_project", args=[self.project.pk])),
            ("get", reverse("owner_delete_project", args=[self.project.pk])),
            ("post", reverse("owner_invite_by_username", args=[self.project.pk])),
            ("post", reverse("owner_generate_invite_code", args=[self.project.pk])),
            ("get", reverse("member_join_project")),
            ("get", reverse("member_invitations")),
            (
                "post",
                reverse("respond_to_invitation", args=[self.invitation.pk, "accept"]),
            ),
        ]

        login_url = reverse("login")
        for method, url in routes:
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url)
                self.assertRedirects(
                    response,
                    f"{login_url}?next={url}",
                    fetch_redirect_response=False,
                )

    def test_root_url_redirects_anonymous_to_login_and_authenticated_to_dashboard(self):
        anon_response = self.client.get("/", follow=True)
        self.assertRedirects(
            anon_response,
            f"{reverse('login')}?next={reverse('dashboard')}",
        )

        self.client.force_login(self.owner)
        owner_response = self.client.get("/", follow=True)
        self.assertRedirects(owner_response, reverse("owner_dashboard"))

    def test_owner_cannot_modify_or_invite_to_another_owners_project(self):
        self.client.force_login(self.other_owner)

        edit_response = self.client.post(
            reverse("owner_edit_project", args=[self.project.pk]),
            {"name": "Hijacked", "description": "Unauthorized edit"},
        )
        delete_response = self.client.post(
            reverse("owner_delete_project", args=[self.project.pk]),
        )
        invite_response = self.client.post(
            reverse("owner_invite_by_username", args=[self.project.pk]),
            {"username": self.member.username},
        )
        code_response = self.client.post(
            reverse("owner_generate_invite_code", args=[self.project.pk]),
        )

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertEqual(invite_response.status_code, 404)
        self.assertEqual(code_response.status_code, 404)

        self.project.refresh_from_db()
        self.assertEqual(self.project.name, "Core Project")
        self.assertEqual(self.project.invite_code, "ZX98CV")

    def test_wrong_role_access_redirects_with_error_message(self):
        self.client.force_login(self.member)
        member_response = self.client.get(reverse("owner_create_project"), follow=True)
        self.assertRedirects(member_response, reverse("member_dashboard"))
        self.assertContains(member_response, "Only project owners can create projects.")
        self.assertContains(member_response, 'class="message error"')

        self.client.force_login(self.owner)
        owner_respond = self.client.post(
            reverse("respond_to_invitation", args=[self.invitation.pk, "accept"]),
            follow=True,
        )
        self.assertRedirects(owner_respond, reverse("owner_dashboard"))
        self.assertContains(
            owner_respond,
            "Only project members can respond to invitations.",
        )
        self.assertContains(owner_respond, 'class="message error"')

    def test_post_only_mutation_endpoints_reject_get_requests(self):
        self.client.force_login(self.owner)
        for route in ("owner_invite_by_username", "owner_generate_invite_code"):
            response = self.client.get(reverse(route, args=[self.project.pk]))
            self.assertEqual(response.status_code, 405)

        self.client.force_login(self.member)
        respond_get = self.client.get(
            reverse("respond_to_invitation", args=[self.invitation.pk, "accept"])
        )
        self.assertEqual(respond_get.status_code, 405)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

    def test_delete_project_get_shows_confirmation_without_deleting(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("owner_delete_project", args=[self.project.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "projects/project_confirm_delete.html")
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_at_only_username_invite_is_rejected(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_invite_by_username", args=[self.project.pk]),
            {"username": "@@@   "},
            follow=True,
        )

        self.assertContains(response, "Enter a valid username.")
        self.assertEqual(ProjectInvitation.objects.count(), 1)

    def test_non_alphanumeric_invite_code_is_rejected_at_form_and_model_levels(self):
        with self.assertRaises(ValidationError):
            Project.objects.create(
                owner=self.owner,
                name="Bad Code Project",
                invite_code="AB-12!",
            )

        self.client.force_login(self.member)
        response = self.client.post(
            reverse("member_join_project"),
            {"code": "!!!!!!"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "code",
            "Invite code must be six uppercase letters or digits.",
        )

    def test_invite_code_rate_limit_blocks_after_five_failed_attempts(self):
        other_member = User.objects.create_user(
            username="rate-limited-member",
            email="rate-limited@example.com",
            full_name="Rate Limited Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.client.force_login(other_member)

        for _ in range(5):
            self.client.post(reverse("member_join_project"), {"code": "WRONG1"})

        blocked_response = self.client.post(
            reverse("member_join_project"),
            {"code": self.project.invite_code},
        )

        self.assertEqual(blocked_response.status_code, 200)
        self.assertContains(
            blocked_response,
            "Too many invalid invite code attempts. Please try again in 5 minutes.",
        )
        self.assertFalse(
            ProjectInvitation.objects.filter(
                project=self.project,
                invitee=other_member,
            ).exists()
        )

    def test_valid_invite_code_resets_failed_attempt_counter(self):
        other_member = User.objects.create_user(
            username="reset-member",
            email="reset-member@example.com",
            full_name="Reset Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.client.force_login(other_member)

        for _ in range(4):
            self.client.post(reverse("member_join_project"), {"code": "WRONG1"})

        success_response = self.client.post(
            reverse("member_join_project"),
            {"code": self.project.invite_code},
        )

        self.assertRedirects(success_response, reverse("member_invitations"))
        self.assertIsNone(cache.get(f"milify:invite_code_attempts:{other_member.pk}"))

    def test_invalid_invitation_response_action_is_rejected(self):
        self.client.force_login(self.member)

        response = self.client.post(
            reverse("respond_to_invitation", args=[self.invitation.pk, "hack"]),
            follow=True,
        )

        self.assertRedirects(response, reverse("member_invitations"))
        self.assertContains(response, "Invalid invitation action.")
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ProjectInvitation.Status.PENDING)

    def test_double_responding_to_invitation_returns_404_without_duplicate_membership(self):
        self.client.force_login(self.member)

        first = self.client.post(
            reverse("respond_to_invitation", args=[self.invitation.pk, "accept"])
        )
        second = self.client.post(
            reverse("respond_to_invitation", args=[self.invitation.pk, "accept"])
        )

        self.assertRedirects(first, reverse("member_dashboard"))
        self.assertEqual(second.status_code, 404)
        self.assertEqual(
            ProjectMember.objects.filter(
                project=self.project,
                user=self.member,
            ).count(),
            1,
        )

    def test_project_fields_are_escaped_against_xss(self):
        payload = "<script>alert('xss')</script>"
        project = Project.objects.create(
            owner=self.owner,
            name=payload,
            description=payload,
        )
        self.client.force_login(self.owner)

        response = self.client.get(reverse("owner_project_detail", args=[project.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, payload)
        self.assertContains(response, "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;")

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_custom_404_and_500_templates_render_when_debug_is_false(self):
        self.client.force_login(self.owner)

        missing_page = self.client.get("/does-not-exist/")
        self.assertEqual(missing_page.status_code, 404)
        self.assertTemplateUsed(missing_page, "404.html")
        self.assertContains(missing_page, "Page not found", status_code=404)
        self.assertNotContains(missing_page, "Using the URLconf defined", status_code=404)

        missing_project = self.client.get(
            reverse("owner_project_detail", args=[999999])
        )
        self.assertEqual(missing_project.status_code, 404)
        self.assertTemplateUsed(missing_project, "404.html")

        rendered_500 = render_to_string("500.html")
        self.assertIn("Something went wrong", rendered_500)
        self.assertIn("Error 500", rendered_500)

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_anonymous_request_renders_custom_404_when_debug_is_false(self):
        response = self.client.get("/does-not-exist-anonymous/")

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, "Page not found", status_code=404)
        self.assertNotContains(response, "Using the URLconf defined", status_code=404)


class DeploymentConfigurationTests(TestCase):
    def test_whitenoise_and_static_root_configured(self):
        middleware = list(settings.MIDDLEWARE)
        security_idx = middleware.index("django.middleware.security.SecurityMiddleware")
        whitenoise_idx = middleware.index("whitenoise.middleware.WhiteNoiseMiddleware")

        self.assertEqual(whitenoise_idx, security_idx + 1)
        self.assertEqual(settings.STATIC_ROOT, settings.BASE_DIR / "staticfiles")

    def test_wsgi_application_loads(self):
        from milify.wsgi import application

        self.assertIsNotNone(application)
        self.assertTrue(callable(application))

    def test_favicon_link_and_route(self):
        login_response = self.client.get(reverse("login"))
        self.assertEqual(login_response.status_code, 200)
        self.assertContains(login_response, 'rel="icon"')
        self.assertContains(login_response, "milify-favicon.png")

        favicon_response = self.client.get("/favicon.ico")
        self.assertEqual(favicon_response.status_code, 301)
        self.assertIn("milify-favicon.png", favicon_response["Location"])


class ProjectPhaseModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="phase-owner",
            email="phase-owner@example.com",
            full_name="Phase Owner",
            role=User.Role.OWNER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Milify")

    def test_phase_can_be_created(self):
        phase = ProjectPhase.objects.create(
            project=self.project,
            name="Planning",
            sequence_order=1,
            description="Initial planning",
        )

        self.assertEqual(str(phase), "1. Planning")
        self.assertEqual(phase.project, self.project)

    def test_phase_name_cannot_be_blank(self):
        with self.assertRaises(ValidationError):
            ProjectPhase.objects.create(
                project=self.project,
                name="   ",
                sequence_order=1,
            )

    def test_phase_sequence_order_must_be_at_least_one(self):
        with self.assertRaises(ValidationError):
            ProjectPhase.objects.create(
                project=self.project,
                name="Zero phase",
                sequence_order=0,
            )

    def test_duplicate_sequence_order_in_same_project_is_rejected(self):
        ProjectPhase.objects.create(
            project=self.project,
            name="Planning",
            sequence_order=1,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProjectPhase.objects.bulk_create(
                    [
                        ProjectPhase(
                            project=self.project,
                            name="Duplicate",
                            sequence_order=1,
                        )
                    ]
                )

    def test_deleting_project_deletes_its_phases(self):
        phase = ProjectPhase.objects.create(
            project=self.project,
            name="Planning",
            sequence_order=1,
        )

        self.project.delete()

        self.assertFalse(ProjectPhase.objects.filter(pk=phase.pk).exists())


class MilestoneModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="milestone-owner",
            email="milestone-owner@example.com",
            full_name="Milestone Owner",
            role=User.Role.OWNER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Milify")
        self.phase = ProjectPhase.objects.create(
            project=self.project,
            name="Build",
            sequence_order=1,
        )

    def test_milestone_can_be_created_with_and_without_due_date(self):
        first = Milestone.objects.create(
            phase=self.phase,
            name="Schema Ready",
            status=Milestone.Status.IN_PROGRESS,
            due_date=date(2026, 12, 15),
        )
        second = Milestone.objects.create(
            phase=self.phase,
            name="Initial Wireframes",
        )

        self.assertEqual(first.due_date, date(2026, 12, 15))
        self.assertEqual(second.status, Milestone.Status.NOT_STARTED)
        self.assertIsNone(second.due_date)

    def test_milestone_name_cannot_be_blank(self):
        with self.assertRaises(ValidationError):
            Milestone.objects.create(phase=self.phase, name="   ")

    def test_milestone_rejects_invalid_status(self):
        with self.assertRaises(ValidationError):
            Milestone.objects.create(
                phase=self.phase,
                name="Invalid Status Milestone",
                status="ARCHIVED",
            )

    def test_deleting_phase_or_project_deletes_milestones(self):
        first = Milestone.objects.create(phase=self.phase, name="M1")
        other_phase = ProjectPhase.objects.create(
            project=self.project,
            name="Test",
            sequence_order=2,
        )
        second = Milestone.objects.create(phase=other_phase, name="M2")

        self.phase.delete()
        self.assertFalse(Milestone.objects.filter(pk=first.pk).exists())
        self.assertTrue(Milestone.objects.filter(pk=second.pk).exists())

        self.project.delete()
        self.assertFalse(Milestone.objects.filter(pk=second.pk).exists())


class PhaseAndMilestoneViewTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="owner1",
            email="owner1@example.com",
            full_name="Owner One",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="owner2",
            email="owner2@example.com",
            full_name="Owner Two",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="member1",
            email="member1@example.com",
            full_name="Member One",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Capstone App")

    def test_owner_can_create_edit_and_delete_phase(self):
        self.client.force_login(self.owner)

        create_response = self.client.post(
            reverse("owner_create_phase", args=[self.project.pk]),
            {
                "name": "Design",
                "sequence_order": 1,
                "description": "Database and UI design",
            },
            follow=True,
        )
        self.assertRedirects(
            create_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertContains(create_response, "1. Design")

        phase = ProjectPhase.objects.get(project=self.project, sequence_order=1)
        edit_response = self.client.post(
            reverse("owner_edit_phase", args=[self.project.pk, phase.pk]),
            {
                "name": "Architecture & Design",
                "sequence_order": 2,
                "description": "Updated phase details",
            },
            follow=True,
        )
        self.assertRedirects(
            edit_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        phase.refresh_from_db()
        self.assertEqual(phase.name, "Architecture & Design")
        self.assertEqual(phase.sequence_order, 2)

        delete_response = self.client.post(
            reverse("owner_delete_phase", args=[self.project.pk, phase.pk]),
            follow=True,
        )
        self.assertRedirects(
            delete_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertFalse(ProjectPhase.objects.filter(pk=phase.pk).exists())

    def test_duplicate_phase_sequence_order_shows_form_error(self):
        ProjectPhase.objects.create(
            project=self.project,
            name="Planning",
            sequence_order=1,
        )
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_create_phase", args=[self.project.pk]),
            {"name": "Build", "sequence_order": 1, "description": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "A phase with this sequence number already exists in this project.",
        )

    def test_owner_can_create_edit_and_delete_milestone(self):
        phase = ProjectPhase.objects.create(
            project=self.project,
            name="Implementation",
            sequence_order=1,
        )
        self.client.force_login(self.owner)

        create_response = self.client.post(
            reverse("owner_create_milestone", args=[self.project.pk, phase.pk]),
            {
                "name": "API Endpoints Complete",
                "status": Milestone.Status.IN_PROGRESS,
                "due_date": "2026-12-20",
                "description": "Finish REST endpoints",
            },
            follow=True,
        )
        self.assertRedirects(
            create_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertContains(create_response, "API Endpoints Complete")

        milestone = Milestone.objects.get(phase=phase)
        edit_response = self.client.post(
            reverse("owner_edit_milestone", args=[self.project.pk, milestone.pk]),
            {
                "name": "API Endpoints Verified",
                "status": Milestone.Status.COMPLETED,
                "due_date": "",
                "description": "All tests pass",
            },
            follow=True,
        )
        self.assertRedirects(
            edit_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        milestone.refresh_from_db()
        self.assertEqual(milestone.name, "API Endpoints Verified")
        self.assertEqual(milestone.status, Milestone.Status.COMPLETED)
        self.assertIsNone(milestone.due_date)

        delete_response = self.client.post(
            reverse("owner_delete_milestone", args=[self.project.pk, milestone.pk]),
            follow=True,
        )
        self.assertRedirects(
            delete_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertFalse(Milestone.objects.filter(pk=milestone.pk).exists())

    def test_other_owner_receives_404_and_member_is_redirected(self):
        phase = ProjectPhase.objects.create(
            project=self.project,
            name="Planning",
            sequence_order=1,
        )
        milestone = Milestone.objects.create(phase=phase, name="Kickoff")

        endpoints = [
            reverse("owner_create_phase", args=[self.project.pk]),
            reverse("owner_edit_phase", args=[self.project.pk, phase.pk]),
            reverse("owner_delete_phase", args=[self.project.pk, phase.pk]),
            reverse("owner_create_milestone", args=[self.project.pk, phase.pk]),
            reverse("owner_edit_milestone", args=[self.project.pk, milestone.pk]),
            reverse("owner_delete_milestone", args=[self.project.pk, milestone.pk]),
        ]

        self.client.force_login(self.other_owner)
        for url in endpoints:
            with self.subTest(actor="other_owner", url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.member)
        for url in endpoints:
            with self.subTest(actor="member", url=url):
                self.assertRedirects(
                    self.client.get(url),
                    reverse("dashboard"),
                    fetch_redirect_response=False,
                )


class MemberManagementAndProjectViewTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="team-owner",
            email="team-owner@example.com",
            full_name="Team Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="other-team-owner",
            email="other-team-owner@example.com",
            full_name="Other Team Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="joined-member",
            email="joined-member@example.com",
            full_name="Joined Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.outsider = User.objects.create_user(
            username="outsider-member",
            email="outsider-member@example.com",
            full_name="Outsider Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(
            owner=self.owner,
            name="Portal Redesign",
            description="Student portal improvements",
        )
        self.membership = ProjectMember.objects.create(
            project=self.project,
            user=self.member,
        )
        self.phase = ProjectPhase.objects.create(
            project=self.project,
            name="Discovery",
            sequence_order=1,
        )
        self.milestone = Milestone.objects.create(
            phase=self.phase,
            name="User Interviews",
            status=Milestone.Status.IN_PROGRESS,
        )

    def test_owner_sees_members_and_can_remove_member_or_cancel_invitation(self):
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.outsider,
        )
        self.client.force_login(self.owner)

        detail = self.client.get(reverse("owner_project_detail", args=[self.project.pk]))
        self.assertContains(detail, "Joined Member")
        self.assertContains(detail, "@joined-member")
        self.assertContains(detail, "@outsider-member")

        remove_response = self.client.post(
            reverse("owner_remove_member", args=[self.project.pk, self.membership.pk]),
            follow=True,
        )
        self.assertRedirects(
            remove_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertFalse(ProjectMember.objects.filter(pk=self.membership.pk).exists())

        cancel_response = self.client.post(
            reverse("owner_cancel_invitation", args=[self.project.pk, invitation.pk]),
            follow=True,
        )
        self.assertRedirects(
            cancel_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertFalse(ProjectInvitation.objects.filter(pk=invitation.pk).exists())

    def test_other_owner_and_member_cannot_remove_member_or_cancel_invitation(self):
        invitation = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.outsider,
        )
        remove_url = reverse(
            "owner_remove_member", args=[self.project.pk, self.membership.pk]
        )
        cancel_url = reverse(
            "owner_cancel_invitation", args=[self.project.pk, invitation.pk]
        )

        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.post(remove_url).status_code, 404)
        self.assertEqual(self.client.post(cancel_url).status_code, 404)

        self.client.force_login(self.member)
        self.assertRedirects(
            self.client.post(remove_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.post(cancel_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )
        self.assertTrue(ProjectMember.objects.filter(pk=self.membership.pk).exists())
        self.assertTrue(ProjectInvitation.objects.filter(pk=invitation.pk).exists())

    def test_member_dashboard_links_to_member_project_detail(self):
        self.client.force_login(self.member)

        dashboard_response = self.client.get(reverse("member_dashboard"))
        detail_url = reverse("member_project_detail", args=[self.project.pk])
        self.assertContains(dashboard_response, detail_url)

        detail_response = self.client.get(detail_url)
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, "Portal Redesign")
        self.assertContains(detail_response, "1. Discovery")
        self.assertContains(detail_response, "User Interviews")
        self.assertContains(detail_response, "Joined Member")
        self.assertNotContains(detail_response, "Add phase")
        self.assertNotContains(detail_response, "Edit project")

    def test_non_member_gets_404_and_owner_is_redirected_from_member_project_detail(self):
        detail_url = reverse("member_project_detail", args=[self.project.pk])

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(detail_url).status_code, 404)

        self.client.force_login(self.owner)
        self.assertRedirects(
            self.client.get(detail_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )


class ProjectTemplateModelTests(TestCase):
    def test_default_templates_and_phases_are_seeded_by_migration(self):
        expected_templates = [
            "Web Application",
            "Mobile Application",
            "API / Backend Service",
            "Capstone / Research System",
        ]
        for name in expected_templates:
            template = ProjectTemplate.objects.get(name=name)
            self.assertEqual(template.phases.count(), 5)
            orders = list(template.phases.values_list("sequence_order", flat=True))
            self.assertEqual(orders, [1, 2, 3, 4, 5])
            milestones = TemplateMilestone.objects.filter(template_phase__template=template)
            tasks = TemplateTask.objects.filter(template_milestone__template_phase__template=template)
            self.assertEqual(milestones.count(), 6)
            self.assertEqual(tasks.count(), 15)
            for phase in template.phases.all():
                self.assertGreaterEqual(phase.milestones.count(), 1)
                for tm in phase.milestones.all():
                    self.assertGreaterEqual(tm.tasks.count(), 2)

    def test_template_name_must_be_unique_and_non_blank(self):
        with self.assertRaises(ValidationError):
            ProjectTemplate.objects.create(name="   ")

        with self.assertRaises(ValidationError):
            ProjectTemplate.objects.create(name="Web Application")

    def test_template_phase_rules_are_enforced(self):
        template = ProjectTemplate.objects.create(name="Desktop Application")

        with self.assertRaises(ValidationError):
            TemplatePhase.objects.create(
                template=template,
                name="   ",
                sequence_order=1,
            )

        with self.assertRaises(ValidationError):
            TemplatePhase.objects.create(
                template=template,
                name="Zero",
                sequence_order=0,
            )

        TemplatePhase.objects.create(
            template=template,
            name="Setup",
            sequence_order=1,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TemplatePhase.objects.bulk_create(
                    [
                        TemplatePhase(
                            template=template,
                            name="Duplicate Order",
                            sequence_order=1,
                        )
                    ]
                )

    def test_deleting_template_cascades_template_phases_and_sets_project_null(self):
        owner = User.objects.create_user(
            username="template-owner",
            email="template-owner@example.com",
            full_name="Template Owner",
            role=User.Role.OWNER,
        )
        template = ProjectTemplate.objects.create(name="Temporary Template")
        template_phase = TemplatePhase.objects.create(
            template=template,
            name="Stage One",
            sequence_order=1,
        )
        project = Project.objects.create(
            owner=owner,
            template=template,
            name="Templated Project",
        )
        project_phase = ProjectPhase.objects.create(
            project=project,
            name=template_phase.name,
            sequence_order=1,
        )

        template.delete()
        project.refresh_from_db()

        self.assertIsNone(project.template)
        self.assertFalse(TemplatePhase.objects.filter(pk=template_phase.pk).exists())
        self.assertTrue(ProjectPhase.objects.filter(pk=project_phase.pk).exists())

    def test_template_milestone_and_task_rules_are_enforced(self):
        template = ProjectTemplate.objects.create(name="CLI Tool")
        t_phase = TemplatePhase.objects.create(
            template=template,
            name="Design",
            sequence_order=1,
        )

        with self.assertRaises(ValidationError):
            TemplateMilestone.objects.create(
                template_phase=t_phase,
                name="   ",
                sequence_order=1,
            )

        with self.assertRaises(ValidationError):
            TemplateMilestone.objects.create(
                template_phase=t_phase,
                name="Zero Milestone",
                sequence_order=0,
            )

        t_milestone = TemplateMilestone.objects.create(
            template_phase=t_phase,
            name="Command Spec",
            sequence_order=1,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TemplateMilestone.objects.bulk_create(
                    [
                        TemplateMilestone(
                            template_phase=t_phase,
                            name="Duplicate Order",
                            sequence_order=1,
                        )
                    ]
                )

        with self.assertRaises(ValidationError):
            TemplateTask.objects.create(
                template_milestone=t_milestone,
                title="   ",
                sequence_order=1,
            )

        with self.assertRaises(ValidationError):
            TemplateTask.objects.create(
                template_milestone=t_milestone,
                title="Invalid Priority",
                priority="URGENT",
                sequence_order=1,
            )

        t_task = TemplateTask.objects.create(
            template_milestone=t_milestone,
            title="Write parser tests",
            priority=TemplateTask.Priority.HIGH,
            sequence_order=1,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TemplateTask.objects.bulk_create(
                    [
                        TemplateTask(
                            template_milestone=t_milestone,
                            title="Duplicate Task Order",
                            priority=TemplateTask.Priority.LOW,
                            sequence_order=1,
                        )
                    ]
                )

        t_phase.delete()
        self.assertFalse(TemplateMilestone.objects.filter(pk=t_milestone.pk).exists())
        self.assertFalse(TemplateTask.objects.filter(pk=t_task.pk).exists())


class ProjectTemplateViewTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="tpl-owner",
            email="tpl-owner@example.com",
            full_name="Template Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="tpl-member",
            email="tpl-member@example.com",
            full_name="Template Member",
            password=self.password,
            role=User.Role.MEMBER,
        )

    def test_owner_creating_project_with_template_copies_phases(self):
        template = ProjectTemplate.objects.get(name="Web Application")
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_create_project"),
            {
                "name": "Student Marketplace",
                "template": template.pk,
                "description": "Campus marketplace app",
            },
            follow=True,
        )

        project = Project.objects.get(name="Student Marketplace")
        self.assertRedirects(
            response,
            reverse("owner_project_detail", args=[project.pk]),
        )
        self.assertEqual(project.template, template)
        self.assertEqual(project.phases.count(), 5)
        self.assertEqual(Milestone.objects.filter(phase__project=project).count(), 6)
        self.assertEqual(Task.objects.filter(milestone__phase__project=project).count(), 15)
        self.assertFalse(
            Milestone.objects.filter(phase__project=project)
            .exclude(status=Milestone.Status.NOT_STARTED)
            .exists()
        )
        self.assertFalse(
            Task.objects.filter(milestone__phase__project=project)
            .exclude(status=Task.Status.TO_DO)
            .exists()
        )
        self.assertFalse(
            Milestone.objects.filter(phase__project=project, due_date__isnull=False).exists()
        )
        self.assertFalse(
            Task.objects.filter(milestone__phase__project=project, deadline__isnull=False).exists()
        )
        first_task = Task.objects.get(
            milestone__phase__project=project,
            title="Define user roles and permissions",
        )
        self.assertEqual(first_task.priority, Task.Priority.HIGH)
        self.assertContains(response, "Web Application")
        self.assertContains(response, "1. Planning &amp; Requirements")
        self.assertContains(response, "5. Deployment")

        ProjectMember.objects.create(project=project, user=self.member)
        self.client.force_login(self.member)
        member_response = self.client.get(
            reverse("member_project_detail", args=[project.pk])
        )
        self.assertContains(member_response, "Web Application")
        self.assertContains(member_response, "1. Planning &amp; Requirements")

    def test_owner_creating_project_without_template_starts_blank(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("owner_create_project"),
            {
                "name": "Custom Blank Project",
                "template": "",
                "description": "No template selected",
            },
            follow=True,
        )

        project = Project.objects.get(name="Custom Blank Project")
        self.assertRedirects(
            response,
            reverse("owner_project_detail", args=[project.pk]),
        )
        self.assertIsNone(project.template)
        self.assertEqual(project.phases.count(), 0)
        self.assertEqual(Milestone.objects.filter(phase__project=project).count(), 0)
        self.assertEqual(Task.objects.filter(milestone__phase__project=project).count(), 0)
        self.assertContains(response, "None (Custom)")

    def test_template_picker_displays_starter_milestone_and_task_counts(self):
        self.client.force_login(self.owner)

        dashboard_response = self.client.get(reverse("owner_dashboard"))
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertContains(dashboard_response, "6 starter milestones")
        self.assertContains(dashboard_response, "15 tasks")

        create_get_response = self.client.get(reverse("owner_create_project"))
        self.assertEqual(create_get_response.status_code, 200)
        self.assertContains(create_get_response, "6 starter milestones")
        self.assertContains(create_get_response, "15 tasks")

    def test_editing_project_keeps_template_and_does_not_overwrite_phases(self):
        template = ProjectTemplate.objects.get(name="API / Backend Service")
        self.client.force_login(self.owner)
        self.client.post(
            reverse("owner_create_project"),
            {
                "name": "Inventory API",
                "template": template.pk,
                "description": "Initial description",
            },
        )
        project = Project.objects.get(name="Inventory API")
        project.phases.filter(sequence_order=5).delete()

        edit_get = self.client.get(reverse("owner_edit_project", args=[project.pk]))
        self.assertNotContains(edit_get, 'name="template"')

        edit_post = self.client.post(
            reverse("owner_edit_project", args=[project.pk]),
            {
                "name": "Inventory Service v2",
                "description": "Updated description",
            },
            follow=True,
        )
        self.assertRedirects(
            edit_post,
            reverse("owner_project_detail", args=[project.pk]),
        )
        project.refresh_from_db()
        self.assertEqual(project.name, "Inventory Service v2")
        self.assertEqual(project.template, template)
        self.assertEqual(project.phases.count(), 4)


class TaskAndAssignmentModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="task-owner",
            email="task-owner@example.com",
            full_name="Task Owner",
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="task-member",
            email="task-member@example.com",
            full_name="Task Member",
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Task Project")
        self.other_project = Project.objects.create(
            owner=self.owner,
            name="Other Project",
        )
        self.phase = ProjectPhase.objects.create(
            project=self.project,
            name="Development",
            sequence_order=1,
        )
        self.milestone = Milestone.objects.create(
            phase=self.phase,
            name="MVP Features",
        )
        self.project_member = ProjectMember.objects.create(
            project=self.project,
            user=self.member,
        )
        self.other_project_member = ProjectMember.objects.create(
            project=self.other_project,
            user=self.member,
        )

    def test_task_can_be_created_with_priority_status_and_deadline(self):
        task = Task.objects.create(
            milestone=self.milestone,
            title="Build task CRUD",
            priority=Task.Priority.HIGH,
            status=Task.Status.IN_PROGRESS,
            deadline=date(2026, 12, 20),
        )

        self.assertEqual(str(task), "Build task CRUD")
        self.assertEqual(task.priority, Task.Priority.HIGH)
        self.assertEqual(task.status, Task.Status.IN_PROGRESS)
        self.assertEqual(task.deadline, date(2026, 12, 20))

    def test_task_rejects_blank_title_invalid_priority_and_invalid_status(self):
        with self.assertRaises(ValidationError):
            Task.objects.create(milestone=self.milestone, title="   ")

        with self.assertRaises(ValidationError):
            Task.objects.create(
                milestone=self.milestone,
                title="Valid",
                priority="URGENT",
            )

        with self.assertRaises(ValidationError):
            Task.objects.create(
                milestone=self.milestone,
                title="Valid",
                status="BLOCKED",
            )

    def test_task_assignment_enforces_uniqueness_and_same_project(self):
        task = Task.objects.create(milestone=self.milestone, title="Write tests")
        TaskAssignment.objects.create(task=task, project_member=self.project_member)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TaskAssignment.objects.bulk_create(
                    [TaskAssignment(task=task, project_member=self.project_member)]
                )

        with self.assertRaises(ValidationError):
            TaskAssignment.objects.create(
                task=task,
                project_member=self.other_project_member,
            )

    def test_deleting_member_or_milestone_or_project_cascades(self):
        first = Task.objects.create(milestone=self.milestone, title="Task 1")
        TaskAssignment.objects.create(task=first, project_member=self.project_member)

        self.project_member.delete()
        self.assertEqual(TaskAssignment.objects.filter(task=first).count(), 0)
        self.assertTrue(Task.objects.filter(pk=first.pk).exists())

        self.milestone.delete()
        self.assertFalse(Task.objects.filter(pk=first.pk).exists())

        new_milestone = Milestone.objects.create(phase=self.phase, name="Second M")
        second = Task.objects.create(milestone=new_milestone, title="Task 2")
        self.project.delete()
        self.assertFalse(Task.objects.filter(pk=second.pk).exists())


class TaskAndAssignmentViewTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="t-owner",
            email="t-owner@example.com",
            full_name="Task Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="t-other-owner",
            email="t-other-owner@example.com",
            full_name="Other Task Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.assigned_member = User.objects.create_user(
            username="t-assigned",
            email="t-assigned@example.com",
            full_name="Assigned Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.unassigned_member = User.objects.create_user(
            username="t-unassigned",
            email="t-unassigned@example.com",
            full_name="Unassigned Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Task Board")
        self.phase = ProjectPhase.objects.create(
            project=self.project,
            name="Execution",
            sequence_order=1,
        )
        self.milestone = Milestone.objects.create(
            phase=self.phase,
            name="Sprint 1",
        )
        self.assigned_membership = ProjectMember.objects.create(
            project=self.project,
            user=self.assigned_member,
        )
        self.unassigned_membership = ProjectMember.objects.create(
            project=self.project,
            user=self.unassigned_member,
        )

    def test_owner_can_create_edit_assign_and_delete_task(self):
        self.client.force_login(self.owner)

        create_response = self.client.post(
            reverse("owner_create_task", args=[self.project.pk, self.milestone.pk]),
            {
                "title": "Design schema",
                "priority": Task.Priority.HIGH,
                "status": Task.Status.TO_DO,
                "deadline": "2026-12-22",
                "description": "Finalize ERD tables",
                "assignees": [self.assigned_membership.pk],
            },
            follow=True,
        )
        self.assertRedirects(
            create_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertContains(create_response, "Design schema")
        self.assertContains(create_response, "@t-assigned")

        task = Task.objects.get(milestone=self.milestone, title="Design schema")
        self.assertEqual(
            list(task.assignments.values_list("project_member_id", flat=True)),
            [self.assigned_membership.pk],
        )

        edit_response = self.client.post(
            reverse("owner_edit_task", args=[self.project.pk, task.pk]),
            {
                "title": "Design schema v2",
                "priority": Task.Priority.LOW,
                "status": Task.Status.IN_PROGRESS,
                "deadline": "",
                "description": "Reassigned task",
                "assignees": [self.unassigned_membership.pk],
            },
            follow=True,
        )
        self.assertRedirects(
            edit_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        task.refresh_from_db()
        self.assertEqual(task.title, "Design schema v2")
        self.assertEqual(task.priority, Task.Priority.LOW)
        self.assertEqual(
            list(task.assignments.values_list("project_member_id", flat=True)),
            [self.unassigned_membership.pk],
        )

        delete_response = self.client.post(
            reverse("owner_delete_task", args=[self.project.pk, task.pk]),
            follow=True,
        )
        self.assertRedirects(
            delete_response,
            reverse("owner_project_detail", args=[self.project.pk]),
        )
        self.assertFalse(Task.objects.filter(pk=task.pk).exists())

    def test_other_owner_and_member_cannot_access_owner_task_routes(self):
        task = Task.objects.create(milestone=self.milestone, title="Protected Task")
        urls = [
            reverse("owner_create_task", args=[self.project.pk, self.milestone.pk]),
            reverse("owner_edit_task", args=[self.project.pk, task.pk]),
            reverse("owner_delete_task", args=[self.project.pk, task.pk]),
        ]

        self.client.force_login(self.other_owner)
        for url in urls:
            with self.subTest(actor="other_owner", url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.assigned_member)
        for url in urls:
            with self.subTest(actor="member", url=url):
                self.assertRedirects(
                    self.client.get(url),
                    reverse("dashboard"),
                    fetch_redirect_response=False,
                )

    def test_assigned_member_can_update_status_from_dashboard_and_project_detail(self):
        task = Task.objects.create(
            milestone=self.milestone,
            title="Implement views",
            priority=Task.Priority.HIGH,
        )
        TaskAssignment.objects.create(
            task=task,
            project_member=self.assigned_membership,
        )

        self.client.force_login(self.assigned_member)
        dash = self.client.get(reverse("member_dashboard"))
        self.assertNotContains(dash, "My assigned tasks")
        self.assertContains(dash, "My tasks due")
        self.assertContains(dash, "Implement views")

        dash_update = self.client.post(
            reverse("member_update_task_status", args=[task.pk]),
            {"status": Task.Status.IN_PROGRESS, "next": "dashboard"},
            follow=True,
        )
        self.assertRedirects(dash_update, reverse("member_dashboard"))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.IN_PROGRESS)

        detail_update = self.client.post(
            reverse("member_update_task_status", args=[task.pk]),
            {"status": Task.Status.COMPLETED},
            follow=True,
        )
        self.assertRedirects(
            detail_update,
            reverse("member_project_detail", args=[self.project.pk]),
        )
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.COMPLETED)

        invalid_update = self.client.post(
            reverse("member_update_task_status", args=[task.pk]),
            {"status": "INVALID"},
            follow=True,
        )
        self.assertContains(invalid_update, "Choose a valid task status.")
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.COMPLETED)

    def test_unassigned_member_gets_404_and_owner_redirected_on_status_update(self):
        task = Task.objects.create(milestone=self.milestone, title="Assigned to someone else")
        TaskAssignment.objects.create(
            task=task,
            project_member=self.assigned_membership,
        )
        status_url = reverse("member_update_task_status", args=[task.pk])

        self.client.force_login(self.unassigned_member)
        detail = self.client.get(reverse("member_project_detail", args=[self.project.pk]))
        self.assertNotContains(detail, status_url)
        self.assertEqual(
            self.client.post(status_url, {"status": Task.Status.COMPLETED}).status_code,
            404,
        )

        self.client.force_login(self.owner)
        self.assertRedirects(
            self.client.post(status_url, {"status": Task.Status.COMPLETED}),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

    def test_removing_member_deletes_their_task_assignments(self):
        task = Task.objects.create(milestone=self.milestone, title="Cleanup check")
        TaskAssignment.objects.create(
            task=task,
            project_member=self.assigned_membership,
        )

        self.client.force_login(self.owner)
        self.client.post(
            reverse(
                "owner_remove_member",
                args=[self.project.pk, self.assigned_membership.pk],
            )
        )

        self.assertFalse(TaskAssignment.objects.filter(task=task).exists())


class ProjectAndTaskSearchFilterTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="sf-owner",
            email="sf-owner@example.com",
            full_name="Search Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="sf-other-owner",
            email="sf-other-owner@example.com",
            full_name="Other Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="sf-member",
            email="sf-member@example.com",
            full_name="Search Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.outsider = User.objects.create_user(
            username="sf-outsider",
            email="sf-outsider@example.com",
            full_name="Outsider Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.alpha_project = Project.objects.create(
            owner=self.owner,
            name="Alpha Portal",
        )
        self.beta_project = Project.objects.create(
            owner=self.owner,
            name="Beta Service",
        )
        self.other_project = Project.objects.create(
            owner=self.other_owner,
            name="Alpha Secret",
        )
        self.membership = ProjectMember.objects.create(
            project=self.alpha_project,
            user=self.member,
        )
        self.other_membership = ProjectMember.objects.create(
            project=self.other_project,
            user=self.outsider,
        )
        self.phase = ProjectPhase.objects.create(
            project=self.alpha_project,
            name="Build",
            sequence_order=1,
        )
        self.other_phase = ProjectPhase.objects.create(
            project=self.other_project,
            name="Secret Phase",
            sequence_order=1,
        )
        self.m1 = Milestone.objects.create(phase=self.phase, name="Database")
        self.m2 = Milestone.objects.create(phase=self.phase, name="Frontend")
        self.other_milestone = Milestone.objects.create(
            phase=self.other_phase,
            name="Other Milestone",
        )

        today = timezone.localdate()
        self.overdue_task = Task.objects.create(
            milestone=self.m1,
            title="Fix schema constraints",
            priority=Task.Priority.HIGH,
            status=Task.Status.TO_DO,
            deadline=today - timedelta(days=2),
        )
        self.completed_past_task = Task.objects.create(
            milestone=self.m1,
            title="Done past task",
            priority=Task.Priority.MEDIUM,
            status=Task.Status.COMPLETED,
            deadline=today - timedelta(days=3),
        )
        self.upcoming_task = Task.objects.create(
            milestone=self.m2,
            title="Polish dashboard UI",
            priority=Task.Priority.LOW,
            status=Task.Status.IN_PROGRESS,
            deadline=today + timedelta(days=5),
        )
        self.no_deadline_task = Task.objects.create(
            milestone=self.m2,
            title="Write README notes",
            priority=Task.Priority.MEDIUM,
            status=Task.Status.TO_DO,
        )
        TaskAssignment.objects.create(
            task=self.overdue_task,
            project_member=self.membership,
        )
        TaskAssignment.objects.create(
            task=self.upcoming_task,
            project_member=self.membership,
        )

    def test_owner_dashboard_project_search_filters_owned_projects(self):
        self.client.force_login(self.owner)

        match_resp = self.client.get(reverse("owner_dashboard"), {"q": "alpha"})
        self.assertContains(match_resp, "Alpha Portal")
        self.assertNotContains(match_resp, "Beta Service")
        self.assertNotContains(match_resp, "Alpha Secret")

        empty_resp = self.client.get(reverse("owner_dashboard"), {"q": "Zebra"})
        self.assertContains(empty_resp, 'No projects match "Zebra".')

    def test_member_dashboard_project_search_filters_joined_projects(self):
        self.client.force_login(self.member)

        match_resp = self.client.get(reverse("member_dashboard"), {"q": "alpha"})
        self.assertContains(match_resp, "Alpha Portal")
        self.assertNotContains(match_resp, "Alpha Secret")

        empty_resp = self.client.get(reverse("member_dashboard"), {"q": "Beta"})
        self.assertContains(empty_resp, 'No joined projects match "Beta".')

    def test_owner_project_detail_filters_tasks_across_all_criteria(self):
        self.client.force_login(self.owner)
        detail_url = reverse("owner_project_detail", args=[self.alpha_project.pk])

        by_query = self.client.get(detail_url, {"q": "schema"})
        self.assertEqual(
            [t.pk for t in by_query.context["filtered_tasks"]],
            [self.overdue_task.pk],
        )

        by_priority_and_assignee = self.client.get(
            detail_url,
            {"priority": Task.Priority.LOW, "assignee": str(self.membership.pk)},
        )
        self.assertEqual(
            [t.pk for t in by_priority_and_assignee.context["filtered_tasks"]],
            [self.upcoming_task.pk],
        )

        by_unassigned = self.client.get(detail_url, {"assignee": "unassigned"})
        self.assertEqual(
            {t.pk for t in by_unassigned.context["filtered_tasks"]},
            {self.completed_past_task.pk, self.no_deadline_task.pk},
        )

        by_overdue = self.client.get(detail_url, {"deadline": "overdue"})
        self.assertEqual(
            [t.pk for t in by_overdue.context["filtered_tasks"]],
            [self.overdue_task.pk],
        )

        by_upcoming = self.client.get(detail_url, {"deadline": "upcoming"})
        self.assertEqual(
            [t.pk for t in by_upcoming.context["filtered_tasks"]],
            [self.upcoming_task.pk],
        )

        by_no_deadline = self.client.get(detail_url, {"deadline": "no_deadline"})
        self.assertEqual(
            [t.pk for t in by_no_deadline.context["filtered_tasks"]],
            [self.no_deadline_task.pk],
        )

        by_milestone = self.client.get(detail_url, {"milestone": self.m1.pk})
        self.assertEqual(
            {t.pk for t in by_milestone.context["filtered_tasks"]},
            {self.overdue_task.pk, self.completed_past_task.pk},
        )

    def test_invalid_filter_inputs_do_not_error_or_leak_other_project_data(self):
        self.client.force_login(self.owner)
        detail_url = reverse("owner_project_detail", args=[self.alpha_project.pk])

        bad_status = self.client.get(detail_url, {"status": "BOGUS"})
        self.assertEqual(bad_status.status_code, 200)
        self.assertEqual(bad_status.context["filtered_tasks"], [])
        self.assertTrue(bad_status.context["task_filter_form"].errors)

        foreign_milestone = self.client.get(
            detail_url,
            {"milestone": self.other_milestone.pk},
        )
        self.assertEqual(foreign_milestone.status_code, 200)
        self.assertEqual(foreign_milestone.context["filtered_tasks"], [])

        foreign_member = self.client.get(
            detail_url,
            {"assignee": str(self.other_membership.pk)},
        )
        self.assertEqual(foreign_member.status_code, 200)
        self.assertEqual(foreign_member.context["filtered_tasks"], [])

    def test_member_project_detail_filtering_and_access_control(self):
        detail_url = reverse("member_project_detail", args=[self.alpha_project.pk])

        self.client.force_login(self.member)
        filtered = self.client.get(detail_url, {"status": Task.Status.IN_PROGRESS})
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(
            [t.pk for t in filtered.context["filtered_tasks"]],
            [self.upcoming_task.pk],
        )
        self.assertContains(filtered, "1 matching task")

        self.client.force_login(self.outsider)
        self.assertEqual(
            self.client.get(detail_url, {"q": "schema"}).status_code,
            404,
        )


class ProjectProgressAndReportTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="pr-owner",
            email="pr-owner@example.com",
            full_name="Progress Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="pr-other-owner",
            email="pr-other-owner@example.com",
            full_name="Other Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="pr-member",
            email="pr-member@example.com",
            full_name="Progress Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.outsider = User.objects.create_user(
            username="pr-outsider",
            email="pr-outsider@example.com",
            full_name="Outsider Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.empty_project = Project.objects.create(
            owner=self.owner,
            name="Empty Project",
        )
        self.project = Project.objects.create(
            owner=self.owner,
            name="Progress Project",
        )
        self.membership = ProjectMember.objects.create(
            project=self.project,
            user=self.member,
        )
        self.phase = ProjectPhase.objects.create(
            project=self.project,
            name="Delivery",
            sequence_order=1,
        )
        self.m_done = Milestone.objects.create(
            phase=self.phase,
            name="Backend Done",
            status=Milestone.Status.COMPLETED,
        )
        self.m_open = Milestone.objects.create(
            phase=self.phase,
            name="UI Polish",
            status=Milestone.Status.IN_PROGRESS,
        )
        today = timezone.localdate()
        self.t_done = Task.objects.create(
            milestone=self.m_done,
            title="Done past task",
            priority=Task.Priority.HIGH,
            status=Task.Status.COMPLETED,
            deadline=today - timedelta(days=2),
        )
        self.t_overdue = Task.objects.create(
            milestone=self.m_open,
            title="Overdue open task",
            priority=Task.Priority.HIGH,
            status=Task.Status.TO_DO,
            deadline=today - timedelta(days=1),
        )
        self.t_upcoming = Task.objects.create(
            milestone=self.m_open,
            title="Upcoming open task",
            priority=Task.Priority.LOW,
            status=Task.Status.IN_PROGRESS,
            deadline=today + timedelta(days=4),
        )
        TaskAssignment.objects.create(
            task=self.t_done,
            project_member=self.membership,
        )
        TaskAssignment.objects.create(
            task=self.t_overdue,
            project_member=self.membership,
        )

    def test_empty_project_renders_zero_progress_cleanly(self):
        self.client.force_login(self.owner)

        dash = self.client.get(reverse("owner_dashboard"))
        self.assertContains(dash, "Tasks: 0/0 (0%)")
        self.assertContains(dash, "Milestones: 0/0 (0%)")

        detail = self.client.get(
            reverse("owner_project_detail", args=[self.empty_project.pk])
        )
        self.assertContains(detail, "Task progress: 0/0 (0%)")

        report = self.client.get(
            reverse("project_progress_report", args=[self.empty_project.pk])
        )
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.context["report"]["summary"]["task_percent"], 0)
        self.assertEqual(report.context["report"]["summary"]["milestone_percent"], 0)
        self.assertContains(report, "No overdue tasks.")
        self.assertContains(report, "No upcoming deadlines.")

    def test_report_computes_accurate_metrics_and_workload_for_owner_and_member(self):
        self.client.force_login(self.owner)
        owner_dash = self.client.get(reverse("owner_dashboard"))
        self.assertContains(owner_dash, "Tasks: 1/3 (33%)")
        self.assertContains(owner_dash, "Milestones: 1/2 (50%)")

        owner_report = self.client.get(
            reverse("project_progress_report", args=[self.project.pk])
        )
        self.assertEqual(owner_report.status_code, 200)
        report_data = owner_report.context["report"]
        self.assertEqual(report_data["summary"]["total_tasks"], 3)
        self.assertEqual(report_data["summary"]["completed_tasks"], 1)
        self.assertEqual(report_data["summary"]["task_percent"], 33)
        self.assertEqual(report_data["summary"]["total_milestones"], 2)
        self.assertEqual(report_data["summary"]["completed_milestones"], 1)
        self.assertEqual(report_data["summary"]["milestone_percent"], 50)
        self.assertEqual(report_data["summary"]["overdue_tasks"], 1)
        self.assertEqual(report_data["summary"]["unassigned_tasks"], 1)
        self.assertEqual(
            [t.pk for t in report_data["overdue_tasks"]],
            [self.t_overdue.pk],
        )
        self.assertEqual(
            [t.pk for t in report_data["upcoming_tasks"]],
            [self.t_upcoming.pk],
        )
        workload = report_data["member_workload"][0]
        self.assertEqual(workload["total"], 2)
        self.assertEqual(workload["completed"], 1)
        self.assertEqual(workload["to_do"], 1)
        self.assertEqual(workload["overdue"], 1)
        self.assertContains(
            owner_report,
            reverse("owner_project_detail", args=[self.project.pk]),
        )

        self.client.force_login(self.member)
        member_dash = self.client.get(reverse("member_dashboard"))
        self.assertContains(member_dash, "Tasks: 1/3 (33%)")
        member_report = self.client.get(
            reverse("project_progress_report", args=[self.project.pk])
        )
        self.assertEqual(member_report.status_code, 200)
        self.assertContains(
            member_report,
            reverse("member_project_detail", args=[self.project.pk]),
        )

    def test_report_requires_auth_and_blocks_unauthorized_users(self):
        report_url = reverse("project_progress_report", args=[self.project.pk])

        self.assertRedirects(
            self.client.get(report_url),
            f"{reverse('login')}?next={report_url}",
            fetch_redirect_response=False,
        )

        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(report_url).status_code, 404)

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(report_url).status_code, 404)


class SDDComplianceAndLifecycleTests(TestCase):
    def test_upcoming_deadline_filter_excludes_completed_tasks(self):
        owner = User.objects.create_user(
            username="upcoming_owner",
            email="upcoming_owner@example.com",
            password="StrongPassword123!",
            full_name="Upcoming Owner",
            role=User.Role.OWNER,
        )
        member = User.objects.create_user(
            username="upcoming_member",
            email="upcoming_member@example.com",
            password="StrongPassword123!",
            full_name="Upcoming Member",
            role=User.Role.MEMBER,
        )
        project = Project.objects.create(owner=owner, name="Deadline Filter Project")
        ProjectMember.objects.create(project=project, user=member)
        phase = ProjectPhase.objects.create(
            project=project, name="Development", sequence_order=1
        )
        milestone = Milestone.objects.create(phase=phase, name="Release")
        future_date = timezone.localdate() + timedelta(days=5)

        active_upcoming = Task.objects.create(
            milestone=milestone,
            title="Active upcoming task",
            status=Task.Status.TO_DO,
            deadline=future_date,
        )
        Task.objects.create(
            milestone=milestone,
            title="Completed future task",
            status=Task.Status.COMPLETED,
            deadline=future_date,
        )

        self.client.force_login(owner)
        owner_resp = self.client.get(
            reverse("owner_project_detail", args=[project.pk]),
            {"deadline": "upcoming"},
        )
        self.assertEqual(owner_resp.status_code, 200)
        self.assertEqual(
            [t.pk for t in owner_resp.context["filtered_tasks"]],
            [active_upcoming.pk],
        )

        self.client.force_login(member)
        member_resp = self.client.get(
            reverse("member_project_detail", args=[project.pk]),
            {"deadline": "upcoming"},
        )
        self.assertEqual(member_resp.status_code, 200)
        self.assertEqual(
            [t.pk for t in member_resp.context["filtered_tasks"]],
            [active_upcoming.pk],
        )

    def test_member_status_update_cannot_tamper_with_other_task_fields(self):
        owner = User.objects.create_user(
            username="br16_owner",
            email="br16_owner@example.com",
            password="StrongPassword123!",
            full_name="BR16 Owner",
            role=User.Role.OWNER,
        )
        member = User.objects.create_user(
            username="br16_member",
            email="br16_member@example.com",
            password="StrongPassword123!",
            full_name="BR16 Member",
            role=User.Role.MEMBER,
        )
        project = Project.objects.create(owner=owner, name="BR16 Project")
        membership = ProjectMember.objects.create(project=project, user=member)
        phase = ProjectPhase.objects.create(
            project=project, name="Build", sequence_order=1
        )
        milestone = Milestone.objects.create(phase=phase, name="Sprint 1")
        original_deadline = timezone.localdate() + timedelta(days=3)
        task = Task.objects.create(
            milestone=milestone,
            title="Original Title",
            description="Original Description",
            priority=Task.Priority.HIGH,
            deadline=original_deadline,
            status=Task.Status.TO_DO,
        )
        TaskAssignment.objects.create(task=task, project_member=membership)

        self.client.force_login(member)
        response = self.client.post(
            reverse("member_update_task_status", args=[task.pk]),
            {
                "status": Task.Status.IN_PROGRESS,
                "title": "Tampered",
                "description": "Tampered",
                "priority": Task.Priority.LOW,
                "deadline": "2099-01-01",
            },
        )
        self.assertRedirects(
            response,
            reverse("member_project_detail", args=[project.pk]),
            fetch_redirect_response=False,
        )

        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.IN_PROGRESS)
        self.assertEqual(task.title, "Original Title")
        self.assertEqual(task.description, "Original Description")
        self.assertEqual(task.priority, Task.Priority.HIGH)
        self.assertEqual(task.deadline, original_deadline)

    def test_full_owner_and_member_sdd_lifecycle_end_to_end(self):
        password = "StrongPassword123!"
        reg_url = reverse("register")
        login_url = reverse("login")

        # 1. Register Owner and Member
        owner_reg = self.client.post(
            reg_url,
            {
                "full_name": "E2E Owner",
                "username": "e2e_owner",
                "email": "e2e_owner@example.com",
                "role": User.Role.OWNER,
                "password1": password,
                "password2": password,
            },
        )
        self.assertRedirects(owner_reg, reg_url, fetch_redirect_response=False)

        member_reg = self.client.post(
            reg_url,
            {
                "full_name": "E2E Member",
                "username": "e2e_member",
                "email": "e2e_member@example.com",
                "role": User.Role.MEMBER,
                "password1": password,
                "password2": password,
            },
        )
        self.assertRedirects(member_reg, reg_url, fetch_redirect_response=False)

        owner = User.objects.get(username="e2e_owner")
        member = User.objects.get(username="e2e_member")

        # 2. Log in as Owner -> redirected to owner_dashboard
        owner_login = self.client.post(
            login_url,
            {"username": "e2e_owner", "password": password},
            follow=True,
        )
        self.assertRedirects(owner_login, reverse("owner_dashboard"))

        # 3. Create project from seeded "Web Application" template
        template = ProjectTemplate.objects.get(name="Web Application")
        create_project_resp = self.client.post(
            reverse("owner_create_project"),
            {
                "name": "E2E Milify App",
                "template": template.pk,
                "description": "End-to-end verification project",
            },
        )
        project = Project.objects.get(name="E2E Milify App")
        self.assertRedirects(
            create_project_resp,
            reverse("owner_project_detail", args=[project.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(project.phases.count(), 5)

        # 4. Add custom phase, milestone, invite code, and invite member by username
        self.client.post(
            reverse("owner_create_phase", args=[project.pk]),
            {
                "name": "Post-Release Maintenance",
                "sequence_order": 6,
                "description": "Ongoing monitoring",
            },
        )
        custom_phase = project.phases.get(sequence_order=6)

        self.client.post(
            reverse("owner_create_milestone", args=[project.pk, custom_phase.pk]),
            {
                "name": "Production Launch",
                "status": Milestone.Status.IN_PROGRESS,
                "due_date": (timezone.localdate() + timedelta(days=10)).isoformat(),
                "description": "Deploy live service",
            },
        )
        milestone = custom_phase.milestones.get(name="Production Launch")

        self.client.post(reverse("owner_generate_invite_code", args=[project.pk]))
        project.refresh_from_db()
        self.assertIsNotNone(project.invite_code)
        self.assertRegex(project.invite_code, r"^[A-Z0-9]{6}$")

        self.client.post(
            reverse("owner_invite_by_username", args=[project.pk]),
            {"username": member.username},
        )
        invitation = ProjectInvitation.objects.get(project=project, invitee=member)

        # 5. Log out Owner, log in as Member, view invitations, and accept
        self.client.post(reverse("logout"))
        member_login = self.client.post(
            login_url,
            {"username": "e2e_member", "password": password},
            follow=True,
        )
        self.assertRedirects(member_login, reverse("member_dashboard"))

        invitations_resp = self.client.get(reverse("member_invitations"))
        self.assertContains(invitations_resp, project.name)

        accept_resp = self.client.post(
            reverse("respond_to_invitation", args=[invitation.pk, "accept"])
        )
        self.assertRedirects(
            accept_resp, reverse("member_dashboard"), fetch_redirect_response=False
        )
        membership = ProjectMember.objects.get(project=project, user=member)

        # 6. Log in as Owner and create assigned task
        self.client.post(reverse("logout"))
        self.client.post(login_url, {"username": "e2e_owner", "password": password})
        task_deadline = (timezone.localdate() + timedelta(days=4)).isoformat()
        self.client.post(
            reverse("owner_create_task", args=[project.pk, milestone.pk]),
            {
                "title": "Verify deployment checklist",
                "priority": Task.Priority.HIGH,
                "status": Task.Status.TO_DO,
                "deadline": task_deadline,
                "description": "Check all production settings",
                "assignees": [str(membership.pk)],
            },
        )
        task = Task.objects.get(milestone=milestone, title="Verify deployment checklist")
        self.assertTrue(
            TaskAssignment.objects.filter(task=task, project_member=membership).exists()
        )

        # 7. Log in as Member, filter tasks, update task status to COMPLETED, check report
        self.client.post(reverse("logout"))
        self.client.post(login_url, {"username": "e2e_member", "password": password})
        filtered_resp = self.client.get(
            reverse("member_project_detail", args=[project.pk]),
            {"priority": Task.Priority.HIGH, "deadline": "upcoming"},
        )
        self.assertEqual(
            [t.pk for t in filtered_resp.context["filtered_tasks"]],
            [task.pk],
        )

        self.client.post(
            reverse("member_update_task_status", args=[task.pk]),
            {"status": Task.Status.COMPLETED},
        )
        member_report = self.client.get(
            reverse("project_progress_report", args=[project.pk])
        )
        self.assertEqual(member_report.status_code, 200)
        summary = member_report.context["report"]["summary"]
        self.assertEqual(summary["completed_tasks"], 1)
        self.assertEqual(summary["total_tasks"], 16)
        self.assertEqual(summary["task_percent"], 6)
        self.assertEqual(member_report.context["report"]["upcoming_tasks"], [])

        # 8. Log in as Owner, complete milestone, verify report, then delete project (BR-18)
        self.client.post(reverse("logout"))
        self.client.post(login_url, {"username": "e2e_owner", "password": password})
        self.client.post(
            reverse("owner_edit_milestone", args=[project.pk, milestone.pk]),
            {
                "name": milestone.name,
                "status": Milestone.Status.COMPLETED,
                "due_date": milestone.due_date.isoformat(),
                "description": milestone.description,
            },
        )
        owner_report = self.client.get(
            reverse("project_progress_report", args=[project.pk])
        )
        owner_summary = owner_report.context["report"]["summary"]
        self.assertEqual(owner_summary["total_milestones"], 7)
        self.assertEqual(owner_summary["completed_milestones"], 1)
        self.assertEqual(owner_summary["milestone_percent"], 14)
        self.assertEqual(owner_summary["task_percent"], 6)

        project_id = project.pk
        delete_resp = self.client.post(reverse("owner_delete_project", args=[project_id]))
        self.assertRedirects(
            delete_resp, reverse("owner_dashboard"), fetch_redirect_response=False
        )

        self.assertFalse(Project.objects.filter(pk=project_id).exists())
        self.assertFalse(ProjectPhase.objects.filter(project_id=project_id).exists())
        self.assertFalse(Milestone.objects.filter(phase__project_id=project_id).exists())
        self.assertFalse(Task.objects.filter(milestone__phase__project_id=project_id).exists())
        self.assertFalse(ProjectMember.objects.filter(project_id=project_id).exists())
        self.assertFalse(
            TaskAssignment.objects.filter(project_member__project_id=project_id).exists()
        )
        self.assertFalse(ProjectInvitation.objects.filter(project_id=project_id).exists())
        self.assertTrue(User.objects.filter(pk=owner.pk).exists())
        self.assertTrue(User.objects.filter(pk=member.pk).exists())
        self.assertTrue(ProjectTemplate.objects.filter(pk=template.pk).exists())


class PhaseBoardAndReorderTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="board_owner",
            email="board_owner@example.com",
            password="StrongPassword123!",
            full_name="Board Owner",
            role=User.Role.OWNER,
        )
        self.other_owner = User.objects.create_user(
            username="board_other_owner",
            email="board_other_owner@example.com",
            password="StrongPassword123!",
            full_name="Other Owner",
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="board_member",
            email="board_member@example.com",
            password="StrongPassword123!",
            full_name="Board Member",
            role=User.Role.MEMBER,
        )
        self.outsider = User.objects.create_user(
            username="board_outsider",
            email="board_outsider@example.com",
            password="StrongPassword123!",
            full_name="Outsider Member",
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Board Project")
        self.membership = ProjectMember.objects.create(
            project=self.project, user=self.member
        )
        self.p1 = ProjectPhase.objects.create(
            project=self.project, name="Discovery", sequence_order=1
        )
        self.p2 = ProjectPhase.objects.create(
            project=self.project, name="Build", sequence_order=2
        )
        self.p3 = ProjectPhase.objects.create(
            project=self.project, name="Launch", sequence_order=3
        )
        self.milestone = Milestone.objects.create(phase=self.p1, name="Kickoff")
        self.task = Task.objects.create(milestone=self.milestone, title="Draft plan")
        TaskAssignment.objects.create(task=self.task, project_member=self.membership)

    def test_owner_and_member_phase_detail_views_and_access_control(self):
        owner_url = reverse("owner_phase_detail", args=[self.project.pk, self.p1.pk])
        member_url = reverse("member_phase_detail", args=[self.project.pk, self.p1.pk])

        self.client.force_login(self.owner)
        owner_resp = self.client.get(owner_url)
        self.assertEqual(owner_resp.status_code, 200)
        self.assertContains(owner_resp, "1. Discovery")
        self.assertContains(owner_resp, "Kickoff")
        self.assertContains(owner_resp, "Draft plan")
        self.assertContains(
            owner_resp, reverse("owner_edit_phase", args=[self.project.pk, self.p1.pk])
        )
        self.assertRedirects(
            self.client.get(member_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.client.force_login(self.member)
        member_resp = self.client.get(member_url)
        self.assertEqual(member_resp.status_code, 200)
        self.assertContains(member_resp, "1. Discovery")
        self.assertContains(member_resp, "Draft plan")
        self.assertContains(
            member_resp, reverse("member_update_task_status", args=[self.task.pk])
        )
        self.assertRedirects(
            self.client.get(owner_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(owner_url).status_code, 404)

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(member_url).status_code, 404)

    def test_owner_reorder_phases_updates_sequence_atomically_and_validates_payload(self):
        reorder_url = reverse("owner_reorder_phases", args=[self.project.pk])

        self.client.force_login(self.member)
        forbidden = self.client.post(
            reorder_url,
            data=json.dumps({"phase_ids": [self.p3.pk, self.p1.pk, self.p2.pk]}),
            content_type="application/json",
        )
        self.assertEqual(forbidden.status_code, 403)

        self.client.force_login(self.other_owner)
        not_found = self.client.post(
            reorder_url,
            data=json.dumps({"phase_ids": [self.p3.pk, self.p1.pk, self.p2.pk]}),
            content_type="application/json",
        )
        self.assertEqual(not_found.status_code, 404)

        self.client.force_login(self.owner)
        bad_payload = self.client.post(
            reorder_url,
            data=json.dumps({"phase_ids": [self.p1.pk, self.p2.pk]}),
            content_type="application/json",
        )
        self.assertEqual(bad_payload.status_code, 400)

        ok_resp = self.client.post(
            reorder_url,
            data=json.dumps({"phase_ids": [self.p3.pk, self.p1.pk, self.p2.pk]}),
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(
            list(self.project.phases.order_by("sequence_order").values_list("pk", flat=True)),
            [self.p3.pk, self.p1.pk, self.p2.pk],
        )

    def test_phase_form_auto_assigns_and_preserves_sequence_order_without_field(self):
        self.client.force_login(self.owner)
        create_url = reverse("owner_create_phase", args=[self.project.pk])

        create_get = self.client.get(create_url)
        self.assertNotContains(create_get, 'name="sequence_order"')

        create_post = self.client.post(
            create_url,
            {"name": "Maintenance", "description": "Post launch"},
            follow=True,
        )
        self.assertRedirects(
            create_post, reverse("owner_project_detail", args=[self.project.pk])
        )
        created = ProjectPhase.objects.get(project=self.project, name="Maintenance")
        self.assertEqual(created.sequence_order, 4)

        edit_url = reverse("owner_edit_phase", args=[self.project.pk, created.pk])
        edit_post = self.client.post(
            edit_url,
            {"name": "Maintenance & Support", "description": "Updated", "next": "phase"},
            follow=True,
        )
        self.assertRedirects(
            edit_post,
            reverse("owner_phase_detail", args=[self.project.pk, created.pk]),
        )
        created.refresh_from_db()
        self.assertEqual(created.sequence_order, 4)

    def test_project_detail_renders_phase_board_members_dialog_and_hides_inline_phase_edit(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("owner_project_detail", args=[self.project.pk]))
        self.assertContains(resp, 'class="phase-board"')
        self.assertContains(resp, 'id="project-members-dialog"')
        self.assertContains(
            resp, reverse("owner_phase_detail", args=[self.project.pk, self.p1.pk])
        )
        self.assertNotContains(
            resp, reverse("owner_edit_phase", args=[self.project.pk, self.p1.pk])
        )

    def test_owner_inbox_shows_activity_and_blocks_members(self):
        self.task.status = Task.Status.COMPLETED
        self.task.save()
        ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=self.outsider,
        )

        inbox_url = reverse("owner_inbox")
        self.client.force_login(self.member)
        self.assertRedirects(
            self.client.get(inbox_url),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.client.force_login(self.owner)
        resp = self.client.get(inbox_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Draft plan")
        self.assertContains(resp, f"@{self.outsider.username}")


class NotificationAndInboxTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="notif-owner",
            email="notif-owner@example.com",
            full_name="Notif Owner",
            password=self.password,
            role=User.Role.OWNER,
        )
        self.member = User.objects.create_user(
            username="notif-member",
            email="notif-member@example.com",
            full_name="Notif Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.other_member = User.objects.create_user(
            username="notif-member2",
            email="notif-member2@example.com",
            full_name="Second Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        self.project = Project.objects.create(owner=self.owner, name="Inbox Tracker")
        self.membership = ProjectMember.objects.create(
            project=self.project, user=self.member
        )
        self.other_membership = ProjectMember.objects.create(
            project=self.project, user=self.other_member
        )
        self.phase = ProjectPhase.objects.create(
            project=self.project, name="Build", sequence_order=1
        )
        self.milestone = Milestone.objects.create(
            phase=self.phase, name="Beta", status=Milestone.Status.IN_PROGRESS
        )

    def test_notification_validation_and_cascade(self):
        with self.assertRaises(ValidationError):
            Notification.objects.create(
                recipient=self.member,
                actor=self.owner,
                project=self.project,
                category=Notification.Category.TASK_ASSIGNED,
                message="   ",
            )

        with self.assertRaises(ValidationError):
            Notification.objects.create(
                recipient=self.member,
                actor=self.owner,
                project=self.project,
                category="INVALID_CATEGORY",
                message="Should fail",
            )

        notif = Notification.objects.create(
            recipient=self.member,
            actor=self.owner,
            project=self.project,
            category=Notification.Category.TASK_ASSIGNED,
            message="Project-scoped notification",
        )
        self.project.delete()
        self.assertFalse(Notification.objects.filter(pk=notif.pk).exists())

    def test_task_create_and_edit_notify_only_newly_assigned_members(self):
        self.client.force_login(self.owner)
        self.client.post(
            reverse("owner_create_task", args=[self.project.pk, self.milestone.pk]),
            {
                "title": "Implement OAuth",
                "priority": Task.Priority.HIGH,
                "status": Task.Status.TO_DO,
                "description": "",
                "assignees": [str(self.membership.pk)],
            },
        )
        task = Task.objects.get(milestone=self.milestone, title="Implement OAuth")
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.member,
                category=Notification.Category.TASK_ASSIGNED,
                is_read=False,
            ).count(),
            1,
        )
        self.assertEqual(Notification.objects.filter(recipient=self.other_member).count(), 0)

        self.client.force_login(self.member)
        member_dash = self.client.get(reverse("member_dashboard"))
        self.assertContains(member_dash, '<span class="sidebar-inbox-badge">1</span>')

        self.client.force_login(self.owner)
        self.client.post(
            reverse("owner_edit_task", args=[self.project.pk, task.pk]),
            {
                "title": "Implement OAuth",
                "priority": Task.Priority.HIGH,
                "status": Task.Status.TO_DO,
                "description": "Updated",
                "assignees": [str(self.membership.pk), str(self.other_membership.pk)],
            },
        )
        self.assertEqual(Notification.objects.filter(recipient=self.member).count(), 1)
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.other_member,
                category=Notification.Category.TASK_ASSIGNED,
            ).count(),
            1,
        )

    def test_member_status_update_notifies_owner_only_when_status_changes(self):
        task = Task.objects.create(
            milestone=self.milestone,
            title="Write deployment guide",
            status=Task.Status.TO_DO,
        )
        TaskAssignment.objects.create(task=task, project_member=self.membership)
        status_url = reverse("member_update_task_status", args=[task.pk])

        self.client.force_login(self.member)
        self.client.post(status_url, {"status": Task.Status.IN_PROGRESS})
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
                category=Notification.Category.TASK_STATUS_UPDATED,
            ).count(),
            1,
        )

        # Submitting same status creates no duplicate notification
        self.client.post(status_url, {"status": Task.Status.IN_PROGRESS})
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
                category=Notification.Category.TASK_STATUS_UPDATED,
            ).count(),
            1,
        )

        self.client.post(status_url, {"status": Task.Status.COMPLETED})
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
                category=Notification.Category.TASK_COMPLETED,
            ).count(),
            1,
        )

    def test_invitation_responses_and_member_removal_create_notifications(self):
        outsider = User.objects.create_user(
            username="notif-outsider",
            email="notif-outsider@example.com",
            full_name="Outsider Member",
            password=self.password,
            role=User.Role.MEMBER,
        )
        accept_invite = ProjectInvitation.objects.create(
            project=self.project,
            invited_by=self.owner,
            invitee=outsider,
        )

        self.client.force_login(outsider)
        self.client.post(
            reverse("respond_to_invitation", args=[accept_invite.pk, "accept"])
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.owner,
                category=Notification.Category.INVITATION_ACCEPTED,
            ).exists()
        )

        second_project = Project.objects.create(owner=self.owner, name="Decline Test")
        decline_invite = ProjectInvitation.objects.create(
            project=second_project,
            invited_by=self.owner,
            invitee=outsider,
        )
        self.client.post(
            reverse("respond_to_invitation", args=[decline_invite.pk, "decline"])
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.owner,
                category=Notification.Category.INVITATION_DECLINED,
            ).exists()
        )

        self.client.force_login(self.owner)
        self.client.post(
            reverse("owner_remove_member", args=[self.project.pk, self.membership.pk])
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.member,
                category=Notification.Category.MEMBER_REMOVED,
            ).exists()
        )

    def test_mark_read_actions_enforced_per_recipient(self):
        n1 = Notification.objects.create(
            recipient=self.owner,
            actor=self.member,
            project=self.project,
            category=Notification.Category.TASK_COMPLETED,
            message="Notification one",
        )
        n2 = Notification.objects.create(
            recipient=self.owner,
            actor=self.member,
            project=self.project,
            category=Notification.Category.INVITATION_ACCEPTED,
            message="Notification two",
        )
        other_notif = Notification.objects.create(
            recipient=self.member,
            actor=self.owner,
            project=self.project,
            category=Notification.Category.TASK_ASSIGNED,
            message="Member notification",
        )

        self.client.force_login(self.owner)
        owner_inbox_resp = self.client.get(reverse("owner_inbox"))
        self.assertContains(owner_inbox_resp, '<span class="sidebar-inbox-badge">2</span>')
        self.assertContains(owner_inbox_resp, "Notification one")
        self.assertContains(owner_inbox_resp, "Mark all as read")

        # GET rejected on POST-only actions
        self.assertEqual(
            self.client.get(reverse("mark_notification_read", args=[n1.pk])).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(reverse("mark_all_notifications_read")).status_code,
            405,
        )

        # Cross-user mark-read returns 404
        self.assertEqual(
            self.client.post(
                reverse("mark_notification_read", args=[other_notif.pk])
            ).status_code,
            404,
        )

        # Single mark-read reduces badge from 2 -> 1
        mark_one = self.client.post(reverse("mark_notification_read", args=[n1.pk]))
        self.assertRedirects(mark_one, reverse("owner_inbox"), fetch_redirect_response=False)
        n1.refresh_from_db()
        self.assertTrue(n1.is_read)
        self.assertIsNotNone(n1.read_at)

        inbox_after_one = self.client.get(reverse("owner_inbox"))
        self.assertContains(inbox_after_one, '<span class="sidebar-inbox-badge">1</span>')

        # Mark all read leaves 0 unread for owner without touching member's notification
        mark_all = self.client.post(reverse("mark_all_notifications_read"))
        self.assertRedirects(mark_all, reverse("owner_inbox"), fetch_redirect_response=False)
        n2.refresh_from_db()
        other_notif.refresh_from_db()
        self.assertTrue(n2.is_read)
        self.assertFalse(other_notif.is_read)

        inbox_after_all = self.client.get(reverse("owner_inbox"))
        self.assertNotContains(inbox_after_all, "sidebar-inbox-badge")
