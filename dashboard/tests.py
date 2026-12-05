from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectInvitation, ProjectMember


User = get_user_model()


class DashboardRoleTests(TestCase):
    def setUp(self):
        self.password = "MilifySafePass!42"
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            full_name="Project Owner",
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

    def test_dashboard_requires_authentication(self):
        response = self.client.get(reverse("dashboard"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('dashboard')}",
            fetch_redirect_response=False,
        )

    def test_dashboard_routes_each_account_to_its_role(self):
        for user, route in (
            (self.owner, "owner_dashboard"),
            (self.member, "member_dashboard"),
        ):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(reverse("dashboard"))
                self.assertRedirects(response, reverse(route))

    def test_each_role_dashboard_shows_its_own_action(self):
        self.client.force_login(self.owner)
        owner_response = self.client.get(reverse("owner_dashboard"))
        self.assertContains(owner_response, "Create project")
        self.assertNotContains(owner_response, "Join project")

        self.client.force_login(self.member)
        member_response = self.client.get(reverse("member_dashboard"))
        self.assertContains(member_response, "Join project")
        self.assertNotContains(member_response, "Create project")

    def test_user_cannot_open_another_roles_dashboard_by_url(self):
        self.client.force_login(self.member)
        self.assertRedirects(
            self.client.get(reverse("owner_dashboard")),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.client.force_login(self.owner)
        self.assertRedirects(
            self.client.get(reverse("member_dashboard")),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

    def test_role_specific_actions_are_protected(self):
        self.client.force_login(self.owner)
        self.assertContains(
            self.client.get(reverse("owner_create_project")),
            "Create project",
        )
        self.assertRedirects(
            self.client.get(reverse("member_join_project")),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.client.force_login(self.member)
        self.assertContains(
            self.client.get(reverse("member_join_project")),
            "Use an invite code",
        )
        self.assertRedirects(
            self.client.get(reverse("owner_create_project")),
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

    def test_navigation_displays_role_badge_and_matching_action(self):
        self.client.force_login(self.owner)
        owner_response = self.client.get(reverse("owner_dashboard"))
        self.assertContains(owner_response, "Owner")
        self.assertContains(owner_response, reverse("owner_create_project"))

        self.client.force_login(self.member)
        member_response = self.client.get(reverse("member_dashboard"))
        self.assertContains(member_response, "Member")
        self.assertContains(member_response, reverse("member_join_project"))

    def test_login_redirects_to_the_selected_role_dashboard(self):
        for user, route in (
            (self.owner, "owner_dashboard"),
            (self.member, "member_dashboard"),
        ):
            with self.subTest(role=user.role):
                response = self.client.post(
                    reverse("login"),
                    {"username": user.username, "password": self.password},
                    follow=True,
                )
                self.assertRedirects(response, reverse(route))

    def test_sidebar_renders_dashboard_expandable_projects_and_no_join_tab(self):
        owned_project = Project.objects.create(owner=self.owner, name="Alpha Roadmap")
        joined_project = Project.objects.create(owner=self.owner, name="Beta Launch")
        invited_project = Project.objects.create(owner=self.owner, name="Gamma Docs")
        ProjectMember.objects.create(project=joined_project, user=self.member)
        ProjectInvitation.objects.create(
            project=invited_project,
            invited_by=self.owner,
            invitee=self.member,
        )

        self.client.force_login(self.owner)
        owner_resp = self.client.get(reverse("owner_dashboard"))
        owner_html = owner_resp.content.decode()
        owner_sidebar = owner_html.split("</aside>", 1)[0]
        self.assertContains(owner_resp, 'id="app-sidebar"')
        self.assertContains(owner_resp, 'id="sidebar-projects-disclosure"')
        self.assertIn("data-sidebar-collapse", owner_sidebar)
        self.assertNotIn("New project", owner_sidebar)
        self.assertContains(owner_resp, 'class="overview-strip"')
        self.assertContains(owner_resp, 'class="project-card"')
        self.assertIn(
            reverse("owner_project_detail", args=[owned_project.pk]),
            owner_sidebar,
        )
        self.assertIn('id="sidebar-inbox-link"', owner_sidebar)
        self.assertIn(reverse("owner_inbox"), owner_sidebar)
        self.assertNotIn('class="inbox-button', owner_html)
        self.assertNotContains(owner_resp, "Join project")

        self.client.force_login(self.member)
        member_resp = self.client.get(reverse("member_dashboard"))
        member_html = member_resp.content.decode()
        member_sidebar = member_html.split("</aside>", 1)[0]
        self.assertContains(member_resp, 'id="app-sidebar"')
        self.assertContains(member_resp, 'id="sidebar-projects-disclosure"')
        self.assertIn("data-sidebar-collapse", member_sidebar)
        self.assertContains(member_resp, 'class="overview-strip"')
        self.assertContains(member_resp, 'class="project-card"')
        self.assertIn(
            reverse("member_project_detail", args=[joined_project.pk]),
            member_sidebar,
        )
        self.assertNotIn(reverse("member_join_project"), member_sidebar)
        self.assertIn('id="sidebar-inbox-link"', member_sidebar)
        self.assertIn(reverse("member_invitations"), member_sidebar)
        self.assertIn('<span class="sidebar-inbox-badge">1</span>', member_sidebar)
        self.assertNotIn('class="inbox-button', member_html)
        self.assertContains(member_resp, "Join project")

        inbox_resp = self.client.get(reverse("member_invitations"))
        inbox_sidebar = inbox_resp.content.decode().split("</aside>", 1)[0]
        self.assertIn('aria-current="page"', inbox_sidebar)
        self.assertContains(inbox_resp, reverse("member_join_project"))
        self.assertContains(inbox_resp, "Join project")

    def test_owner_dashboard_search_keeps_sidebar_consistent(self):
        Project.objects.create(owner=self.owner, name="Alpha Roadmap")
        Project.objects.create(owner=self.owner, name="Beta Service")

        self.client.force_login(self.owner)
        resp = self.client.get(reverse("owner_dashboard"), {"q": "Alpha"})
        self.assertContains(resp, "Alpha Roadmap")
        self.assertNotContains(resp, "Beta Service")
