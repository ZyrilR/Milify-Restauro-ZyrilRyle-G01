from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import RestrictedError
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Project, ProjectInvitation, ProjectMember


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
