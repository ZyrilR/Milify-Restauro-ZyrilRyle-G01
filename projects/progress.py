from django.db.models import Count, Q
from django.utils import timezone

from .models import Milestone, Task


def _percent(completed, total):
    return round((completed / total) * 100) if total > 0 else 0


def build_project_progress_map(project_ids):
    ids = list(project_ids)
    if not ids:
        return {}

    progress_map = {
        project_id: {
            "total_milestones": 0,
            "completed_milestones": 0,
            "milestone_percent": 0,
            "total_tasks": 0,
            "completed_tasks": 0,
            "task_percent": 0,
            "overdue_tasks": 0,
        }
        for project_id in ids
    }

    milestone_rows = (
        Milestone.objects.filter(phase__project_id__in=ids)
        .values("phase__project_id")
        .annotate(
            total=Count("milestone_id"),
            completed=Count(
                "milestone_id",
                filter=Q(status=Milestone.Status.COMPLETED),
            ),
        )
    )
    for row in milestone_rows:
        entry = progress_map[row["phase__project_id"]]
        entry["total_milestones"] = row["total"]
        entry["completed_milestones"] = row["completed"]
        entry["milestone_percent"] = _percent(row["completed"], row["total"])

    today = timezone.localdate()
    task_rows = (
        Task.objects.filter(milestone__phase__project_id__in=ids)
        .values("milestone__phase__project_id")
        .annotate(
            total=Count("task_id"),
            completed=Count(
                "task_id",
                filter=Q(status=Task.Status.COMPLETED),
            ),
            overdue=Count(
                "task_id",
                filter=Q(deadline__lt=today) & ~Q(status=Task.Status.COMPLETED),
            ),
        )
    )
    for row in task_rows:
        entry = progress_map[row["milestone__phase__project_id"]]
        entry["total_tasks"] = row["total"]
        entry["completed_tasks"] = row["completed"]
        entry["task_percent"] = _percent(row["completed"], row["total"])
        entry["overdue_tasks"] = row["overdue"]

    return progress_map


def build_project_report(project):
    today = timezone.localdate()
    phases = list(
        project.phases.prefetch_related(
            "milestones__tasks__assignments__project_member__user"
        )
    )
    memberships = list(project.memberships.select_related("user").order_by("joined_at"))

    workload_by_member = {
        membership.pk: {
            "membership": membership,
            "total": 0,
            "to_do": 0,
            "in_progress": 0,
            "completed": 0,
            "overdue": 0,
        }
        for membership in memberships
    }

    status_totals = {code: 0 for code, _ in Task.Status.choices}
    priority_totals = {code: 0 for code, _ in Task.Priority.choices}
    phase_rows = []
    overdue_tasks = []
    upcoming_tasks = []

    total_milestones = 0
    completed_milestones = 0
    total_tasks = 0
    completed_tasks = 0
    unassigned_tasks = 0

    for phase in phases:
        phase_total_tasks = 0
        phase_completed_tasks = 0
        milestone_rows = []

        for milestone in phase.milestones.all():
            total_milestones += 1
            if milestone.status == Milestone.Status.COMPLETED:
                completed_milestones += 1

            milestone_tasks = list(milestone.tasks.all())
            m_total = len(milestone_tasks)
            m_completed = 0

            for task in milestone_tasks:
                total_tasks += 1
                phase_total_tasks += 1
                status_totals[task.status] += 1
                priority_totals[task.priority] += 1

                is_completed = task.status == Task.Status.COMPLETED
                if is_completed:
                    completed_tasks += 1
                    phase_completed_tasks += 1
                    m_completed += 1

                is_overdue = bool(
                    task.deadline and task.deadline < today and not is_completed
                )
                if is_overdue:
                    overdue_tasks.append(task)
                elif task.deadline and task.deadline >= today and not is_completed:
                    upcoming_tasks.append(task)

                assignments = list(task.assignments.all())
                if not assignments:
                    unassigned_tasks += 1
                for assignment in assignments:
                    bucket = workload_by_member.get(assignment.project_member_id)
                    if bucket is not None:
                        bucket["total"] += 1
                        if task.status == Task.Status.TO_DO:
                            bucket["to_do"] += 1
                        elif task.status == Task.Status.IN_PROGRESS:
                            bucket["in_progress"] += 1
                        elif task.status == Task.Status.COMPLETED:
                            bucket["completed"] += 1
                        if is_overdue:
                            bucket["overdue"] += 1

            milestone_rows.append(
                {
                    "milestone": milestone,
                    "total_tasks": m_total,
                    "completed_tasks": m_completed,
                    "percent": _percent(m_completed, m_total),
                }
            )

        phase_rows.append(
            {
                "phase": phase,
                "milestones": milestone_rows,
                "total_tasks": phase_total_tasks,
                "completed_tasks": phase_completed_tasks,
                "percent": _percent(phase_completed_tasks, phase_total_tasks),
            }
        )

    overdue_tasks.sort(key=lambda t: (t.deadline, t.task_id))
    upcoming_tasks.sort(key=lambda t: (t.deadline, t.task_id))

    return {
        "summary": {
            "total_milestones": total_milestones,
            "completed_milestones": completed_milestones,
            "milestone_percent": _percent(completed_milestones, total_milestones),
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "task_percent": _percent(completed_tasks, total_tasks),
            "overdue_tasks": len(overdue_tasks),
            "unassigned_tasks": unassigned_tasks,
            "member_count": len(memberships),
        },
        "status_counts": [
            {
                "code": code,
                "label": label,
                "count": status_totals[code],
                "percent": _percent(status_totals[code], total_tasks),
            }
            for code, label in Task.Status.choices
        ],
        "priority_counts": [
            {
                "code": code,
                "label": label,
                "count": priority_totals[code],
                "percent": _percent(priority_totals[code], total_tasks),
            }
            for code, label in reversed(Task.Priority.choices)
        ],
        "phase_rows": phase_rows,
        "member_workload": list(workload_by_member.values()),
        "overdue_tasks": overdue_tasks,
        "upcoming_tasks": upcoming_tasks,
    }
