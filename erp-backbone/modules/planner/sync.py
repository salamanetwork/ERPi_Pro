import re
from django.contrib.auth import get_user_model
from django.db import transaction
from backbone.models import ExperienceNotice
from .models import PlannerBoard, PlannerBucket, PlannerCard, BoardMember, WorkGroup, WorkGroupMember

User = get_user_model()
MENTION_RE = re.compile(r"@([A-Za-z0-9_.-]+)")


def emit_db_notification(user, key, kind, object_id, event):
    if not user or not getattr(user, "is_active", True):
        return
    ExperienceNotice.objects.update_or_create(
        user=user,
        key=str(key)[:120],
        defaults={
            "kind": str(kind)[:30],
            "object_id": int(object_id or 0),
            "event": str(event)[:30],
        },
    )


def dispatch_mentions(text, actor, kind, object_id, event_prefix="mention", extra_users=None):
    if not text and not extra_users:
        return []
    handles = set(MENTION_RE.findall(text or ""))
    notified = {}
    if handles:
        for u in User.objects.filter(username__in=handles, is_active=True):
            if not actor or u.id != actor.id:
                notified[u.id] = u
        for grp in WorkGroup.objects.filter(handle__in=handles, is_active=True).prefetch_related("members__user"):
            for gm in grp.members.all():
                if gm.user and gm.user.is_active and (not actor or gm.user.id != actor.id):
                    notified[gm.user.id] = gm.user
    for u in (extra_users or []):
        if u and getattr(u, "is_active", True) and (not actor or u.id != actor.id):
            notified[u.id] = u
    for uid, u in notified.items():
        emit_db_notification(
            u,
            key=f"{event_prefix}:{kind}:{object_id}:u{uid}",
            kind=kind,
            object_id=object_id,
            event=event_prefix,
        )
    return list(notified.keys())


def ensure_project_board(project):
    from projects.models import Membership, Task as ProjectTask

    with transaction.atomic():
        memberships = list(Membership.objects.filter(project=project, active=True).select_related("user"))
        owner_user = None
        for m in memberships:
            if "manager" in (m.role or "").lower():
                owner_user = m.user
                break
        if not owner_user and memberships:
            owner_user = memberships[0].user
        if not owner_user:
            owner_user = User.objects.filter(is_superuser=True, is_active=True).first() or User.objects.filter(is_active=True).first()
        if not owner_user:
            return None

        board_title = f"{project.code} · {project.name}"
        custom_cfg = [
            {"id": "__meta_start_date", "name": "Start Date", "type": "date", "value": str(project.start) if project.start else ""},
            {"id": "__meta_due_date", "name": "Due Date", "type": "date", "value": str(project.end) if project.end else ""},
            {"id": "__meta_project_code", "name": "Project Code", "type": "text", "value": project.code},
        ]
        board, created = PlannerBoard.objects.get_or_create(
            project_id=project.id,
            defaults={
                "site_id": project.site_id,
                "owner": owner_user,
                "title": board_title[:200],
                "description": f"Auto-synced with Project {project.code} ({project.state})",
                "visibility": "shared",
                "background": "linear-gradient(135deg,#0f172a,#1d4ed8)",
                "custom_fields_config": custom_cfg,
            },
        )
        if not created:
            changed = False
            if board.title != board_title[:200]:
                board.title = board_title[:200]
                changed = True
            if board.site_id != project.site_id:
                board.site_id = project.site_id
                changed = True
            if board.visibility != "shared":
                board.visibility = "shared"
                changed = True
            if changed:
                board.save(update_fields=["title", "site_id", "visibility", "updated_at"])


        # Ensure default Kanban buckets mapped to Project Task states
        bucket_specs = [
            ("todo", "To Do", "#3b82f6", "not_started", False, 0),
            ("in_progress", "In Progress", "#f59e0b", "in_progress", False, 1),
            ("done", "Done", "#10b981", "completed", True, 2),
        ]
        buckets_by_state = {}
        existing_buckets = list(board.buckets.all().order_by("position", "id"))
        for state_key, label, color, auto_prog, auto_comp, pos in bucket_specs:
            matched = next(
                (bk for bk in existing_buckets if bk.auto_progress == auto_prog or bk.title.strip().lower() == label.lower()),
                None,
            )
            if not matched:
                matched = PlannerBucket.objects.create(
                    board=board,
                    title=label,
                    color=color,
                    position=pos,
                    auto_progress=auto_prog,
                    auto_complete=auto_comp,
                )
            buckets_by_state[state_key] = matched

        # Sync Project Memberships -> BoardMember
        active_user_ids = {board.owner_id}
        for m in memberships:
            active_user_ids.add(m.user_id)
            role = "manager" if "manager" in (m.role or "").lower() else "member"
            bm, bm_created = BoardMember.objects.get_or_create(
                board=board, user=m.user, defaults={"role": role}
            )
            if not bm_created and bm.role != role and m.user_id != board.owner_id:
                bm.role = role
                bm.save(update_fields=["role"])

        # Sync Project Tasks -> PlannerCards
        for pt in ProjectTask.objects.filter(project=project).select_related("owner__user"):
            sync_project_task_to_card(pt, board=board, buckets_by_state=buckets_by_state)

        return board


def sync_project_task_to_card(pt, board=None, buckets_by_state=None):
    if board is None:
        board = PlannerBoard.objects.filter(project_id=pt.project_id).first()
        if board is None:
            board = ensure_project_board(pt.project)
    if board is None:
        return None

    if buckets_by_state is None:
        all_b = list(board.buckets.all().order_by("position", "id"))
        buckets_by_state = {
            "todo": next((b for b in all_b if b.auto_progress == "not_started" or "to do" in b.title.lower()), all_b[0] if all_b else None),
            "in_progress": next((b for b in all_b if b.auto_progress == "in_progress" or "progress" in b.title.lower()), all_b[0] if all_b else None),
            "done": next((b for b in all_b if b.auto_progress == "completed" or "done" in b.title.lower()), all_b[-1] if all_b else None),
        }

    st = (pt.state or "todo").strip().lower()
    if st in ("done", "completed", "closed"):
        target_bucket = buckets_by_state.get("done")
        prog = "completed"
    elif st in ("in_progress", "doing", "active"):
        target_bucket = buckets_by_state.get("in_progress")
        prog = "in_progress"
    else:
        target_bucket = buckets_by_state.get("todo")
        prog = "not_started"

    if not target_bucket:
        target_bucket = PlannerBucket.objects.create(board=board, title="To Do", position=0)

    est_mins = int(float(pt.planned_hours or 0) * 60)
    priority = "urgent" if pt.milestone else "medium"
    card, created = PlannerCard.objects.get_or_create(
        project_task_id=pt.id,
        defaults={
            "board": board,
            "bucket": target_bucket,
            "created_by": board.owner,
            "title": pt.title[:300],
            "progress": prog,
            "priority": priority,
            "due_date": pt.due,
            "estimate_minutes": est_mins,
            "labels": ["Milestone"] if pt.milestone else [],
        },
    )
    if not created:
        card.board = board
        card.bucket = target_bucket
        card.title = pt.title[:300]
        card.progress = prog
        card.due_date = pt.due
        card.estimate_minutes = est_mins
        if pt.milestone and "Milestone" not in (card.labels or []):
            card.labels = [*(card.labels or []), "Milestone"]
        card._skip_project_sync = True
        card.save(update_fields=["board", "bucket", "title", "progress", "due_date", "estimate_minutes", "labels", "updated_at"])

    if pt.owner and pt.owner.user_id:
        card.assignees.set([pt.owner.user_id])
    return card



def sync_card_back_to_project(card):
    if getattr(card, "_skip_project_sync", False) or not card.project_task_id:
        return
    from projects.models import Task as ProjectTask
    pt = ProjectTask.objects.filter(id=card.project_task_id).first()
    if not pt:
        return
    b_title = (card.bucket.title if card.bucket else "").lower()
    if card.progress == "completed" or "done" in b_title:
        new_state = "done"
    elif card.progress == "in_progress" or "progress" in b_title:
        new_state = "in_progress"
    else:
        new_state = "todo"

    updates = []
    if pt.title != card.title[:120]:
        pt.title = card.title[:120]
        updates.append("title")
    if pt.state != new_state:
        pt.state = new_state
        updates.append("state")
    if card.due_date and pt.due != card.due_date:
        pt.due = card.due_date
        updates.append("due")
    if updates:
        pt._skip_planner_sync = True
        pt.save(update_fields=updates)


def sync_all_projects():
    from projects.models import Project
    count = 0
    for proj in Project.objects.all().order_by("id"):
        if ensure_project_board(proj):
            count += 1
    return count
