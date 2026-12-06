from django.urls import path

from . import views


urlpatterns = [
    path("owner/inbox/", views.owner_inbox, name="owner_inbox"),
    path(
        "notifications/<int:pk>/read/",
        views.mark_notification_read,
        name="mark_notification_read",
    ),
    path(
        "notifications/read-all/",
        views.mark_all_notifications_read,
        name="mark_all_notifications_read",
    ),
    path("owner/create-project/", views.owner_create_project, name="owner_create_project"),
    path("owner/projects/<int:pk>/", views.owner_project_detail, name="owner_project_detail"),
    path("owner/projects/<int:pk>/edit/", views.owner_edit_project, name="owner_edit_project"),
    path("owner/projects/<int:pk>/delete/", views.owner_delete_project, name="owner_delete_project"),
    path(
        "owner/projects/<int:project_pk>/phases/new/",
        views.owner_create_phase,
        name="owner_create_phase",
    ),
    path(
        "owner/projects/<int:project_pk>/phases/reorder/",
        views.owner_reorder_phases,
        name="owner_reorder_phases",
    ),
    path(
        "owner/projects/<int:project_pk>/phases/<int:pk>/",
        views.owner_phase_detail,
        name="owner_phase_detail",
    ),
    path(
        "owner/projects/<int:project_pk>/phases/<int:pk>/edit/",
        views.owner_edit_phase,
        name="owner_edit_phase",
    ),
    path(
        "owner/projects/<int:project_pk>/phases/<int:pk>/delete/",
        views.owner_delete_phase,
        name="owner_delete_phase",
    ),
    path(
        "owner/projects/<int:project_pk>/phases/<int:phase_pk>/milestones/new/",
        views.owner_create_milestone,
        name="owner_create_milestone",
    ),
    path(
        "owner/projects/<int:project_pk>/milestones/<int:pk>/edit/",
        views.owner_edit_milestone,
        name="owner_edit_milestone",
    ),
    path(
        "owner/projects/<int:project_pk>/milestones/<int:pk>/delete/",
        views.owner_delete_milestone,
        name="owner_delete_milestone",
    ),
    path(
        "owner/projects/<int:project_pk>/milestones/<int:milestone_pk>/tasks/new/",
        views.owner_create_task,
        name="owner_create_task",
    ),
    path(
        "owner/projects/<int:project_pk>/tasks/<int:pk>/edit/",
        views.owner_edit_task,
        name="owner_edit_task",
    ),
    path(
        "owner/projects/<int:project_pk>/tasks/<int:pk>/delete/",
        views.owner_delete_task,
        name="owner_delete_task",
    ),
    path(
        "owner/projects/<int:project_pk>/members/<int:pk>/remove/",
        views.owner_remove_member,
        name="owner_remove_member",
    ),
    path(
        "owner/projects/<int:project_pk>/invitations/<int:pk>/cancel/",
        views.owner_cancel_invitation,
        name="owner_cancel_invitation",
    ),
    path(
        "owner/projects/<int:pk>/invite-user/",
        views.owner_invite_by_username,
        name="owner_invite_by_username",
    ),
    path(
        "owner/projects/<int:pk>/generate-invite-code/",
        views.owner_generate_invite_code,
        name="owner_generate_invite_code",
    ),
    path("member/projects/<int:pk>/", views.member_project_detail, name="member_project_detail"),
    path(
        "member/projects/<int:project_pk>/phases/<int:pk>/",
        views.member_phase_detail,
        name="member_phase_detail",
    ),
    path("projects/<int:pk>/report/", views.project_progress_report, name="project_progress_report"),
    path(
        "member/tasks/<int:pk>/status/",
        views.member_update_task_status,
        name="member_update_task_status",
    ),
    path("member/join-project/", views.member_join_project, name="member_join_project"),
    path("member/invitations/", views.member_invitations, name="member_invitations"),
    path(
        "invitations/<int:pk>/<str:response>/",
        views.respond_to_invitation,
        name="respond_to_invitation",
    ),
]
