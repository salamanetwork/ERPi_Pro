import json
from datetime import date, datetime, timedelta
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.http import JsonResponse
from django.utils import timezone
from backbone.access import has_permission
def site_ids_for(user, perm):
    return [s.id for s in Site.objects.all() if has_permission(user, perm, s.id)]
from functools import wraps
from backbone.http import Problem

def require_methods(methods):
    def dec(fn):
        @wraps(fn)
        def wrap(request, *a, **kw):
            if request.method not in methods:
                raise Problem("method_not_allowed", 405)
            return fn(request, *a, **kw)
        return wrap
    return dec

def require_auth(fn):
    @wraps(fn)
    def wrap(request, *a, **kw):
        if not getattr(request, "user", None) or not request.user.is_authenticated:
            raise Problem("unauthenticated", 401)
        return fn(request, *a, **kw)
    return wrap

from backbone.models import Site
from .access import MODULE, accessible_boards, get_board, require_board_role
from .sync import dispatch_mentions, sync_all_projects
from .models import (
    WorkGroup,
    WorkGroupMember,
    InternalMessage,
    BoardMember, CardActivity, CardAttachment, CardChecklistItem,
    CardComment, CardTimeLog, PlannerBoard, PlannerBucket, PlannerCard, PlannerSection
)

User = get_user_model()
DEFAULT_LABELS = [
    {"id": "pink", "name": "Urgent / Hotfix", "color": "#ec4899"},
    {"id": "red", "name": "Blocked", "color": "#ef4444"},
    {"id": "amber", "name": "Review", "color": "#f59e0b"},
    {"id": "green", "name": "Approved", "color": "#10b981"},
    {"id": "blue", "name": "Feature", "color": "#3b82f6"},
    {"id": "purple", "name": "Design", "color": "#8b5cf6"},
]

def _body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        raise Problem("invalid_json", 400)

def _user_dict(u):
    if not u:
        return None
    full = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
    return {"id": u.id, "username": u.username, "email": getattr(u, "email", "") or "", "name": full or u.username}

def _log(card, user, text):
    CardActivity.objects.create(card=card, actor=user, action=text[:250])

def _apply_bucket_rules(card):
    if card.skip_bucket_rules or not card.bucket_id:
        return
    b = card.bucket
    if b.auto_progress in ("not_started", "in_progress", "completed"):
        card.progress = b.auto_progress
    if b.auto_complete:
        card.progress = "completed"
        if not card.completed_at:
            card.completed_at = timezone.now()
    elif card.progress != "completed":
        card.completed_at = None

def _card_dict(c):
    live = c.logged_seconds
    if c.active_timer_started_at:
        live += max(0, int((timezone.now() - c.active_timer_started_at).total_seconds()))
    return {
        "id": c.id, "board_id": c.board_id, "bucket_id": c.bucket_id, "parent_card_id": c.parent_card_id,
        "title": c.title, "description": c.description, "position": c.position,
        "progress": c.progress, "priority": c.priority,
        "labels": c.labels or [], "custom_values": c.custom_values or {},
        "start_date": c.start_date.isoformat() if c.start_date else None,
        "due_date": c.due_date.isoformat() if c.due_date else None,
        "due_time": c.due_time.strftime("%H:%M") if c.due_time else None,
        "reminder_at": c.reminder_at.isoformat() if c.reminder_at else None,
        "repeat_rule": c.repeat_rule, "cover_color": c.cover_color, "cover_image": c.cover_image,
        "show_description_on_card": c.show_description_on_card,
        "show_checklist_on_card": c.show_checklist_on_card,
        "show_attachments_on_card": c.show_attachments_on_card,
        "skip_bucket_rules": c.skip_bucket_rules,
        "my_day_date": c.my_day_date.isoformat() if c.my_day_date else None,
        "estimate_minutes": c.estimate_minutes, "logged_seconds": c.logged_seconds, "live_seconds": live,
        "timer_running": bool(c.active_timer_started_at),
        "active_timer_user": _user_dict(c.active_timer_user),
        "archived": c.archived, "revision": c.revision,
        "completed_at": c.completed_at.isoformat() if c.completed_at else None,
        "assignees": [_user_dict(u) for u in c.assignees.all()],
        "linked_card_ids": list(c.linked_cards.values_list("id", flat=True)),
        "subtasks": [{"id": s.id, "title": s.title, "progress": s.progress} for s in c.subtasks.filter(archived=False)],
        "checklist": [{"id": i.id, "title": i.title, "is_done": i.is_done, "position": i.position} for i in c.checklist_items.all()],
        "attachments": [{"id": a.id, "name": a.name, "url": a.url, "kind": a.kind, "size_bytes": a.size_bytes} for a in c.attachments.all()],
        "comments": [{"id": m.id, "body": m.body, "author": _user_dict(m.author), "created_at": m.created_at.isoformat()} for m in c.comments.all()[:30]],
        "time_logs": [{"id": t.id, "seconds": t.seconds, "note": t.note, "user": _user_dict(t.user), "logged_at": t.logged_at.isoformat()} for t in c.time_logs.all()[:20]],
        "activities": [{"id": a.id, "action": a.action, "actor": _user_dict(a.actor), "created_at": a.created_at.isoformat()} for a in c.activities.all()[:25]],
    }

def _board_dict(b, user, full=False):
    role = "manager" if b.owner_id == user.id else getattr(BoardMember.objects.filter(board=b, user=user).first(), "role", "viewer")
    starred = b.starred if b.owner_id == user.id else getattr(BoardMember.objects.filter(board=b, user=user).first(), "starred", False)
    if b.owner_id == user.id:
        my_role = "manager"
    else:
        _mem = BoardMember.objects.filter(board=b, user=user).first()
        my_role = _mem.role if _mem else "viewer"
    out = {
        "id": b.id, "site_id": b.site_id, "section_id": b.section_id,
        "title": b.title, "description": b.description, "visibility": b.visibility,
        "my_role": my_role,
        "background": b.background, "icon": b.icon, "starred": starred,
        "archived": b.archived, "is_template": b.is_template, "role": role,
        "owner": _user_dict(b.owner), "revision": b.revision,
        "labels_config": b.labels_config or DEFAULT_LABELS,
        "custom_fields_config": b.custom_fields_config or [],
        "open_count": b.cards.filter(archived=False).exclude(progress="completed").count(),
    }
    if full:
        out["members"] = [{"id": m.id, "user": _user_dict(m.user), "role": m.role} for m in b.members.select_related("user")]
        out["site_users"] = [_user_dict(u) for u in User.objects.filter(is_active=True).order_by("username") if has_permission(u, "planner.view", b.site_id)] if my_role == "manager" else []
        out["buckets"] = [{"id": k.id, "title": k.title, "color": k.color, "position": k.position, "wip_limit": k.wip_limit, "auto_progress": k.auto_progress, "auto_complete": k.auto_complete} for k in b.buckets.all()]
        qs = b.cards.select_related("active_timer_user").prefetch_related("assignees", "linked_cards", "subtasks", "checklist_items", "attachments", "comments__author", "time_logs__user", "activities__actor")
        out["cards"] = [_card_dict(c) for c in qs]
    return out

@require_methods(["GET"])
@require_auth
def bootstrap(request):
    user = request.user
    boards_qs = accessible_boards(user).select_related("owner", "section")
    if not boards_qs.exists():
        sids = site_ids_for(user, "planner.view")
        if sids:
            site = Site.objects.filter(id__in=sids).first()
            if site:
                b = PlannerBoard.objects.create(site=site, owner=user, title="My Personal Board", visibility="personal", labels_config=DEFAULT_LABELS)
                for idx, (t, ap, ac) in enumerate([("To Do", "not_started", False), ("In Progress", "in_progress", False), ("Review", "", False), ("Done", "completed", True)]):
                    PlannerBucket.objects.create(board=b, title=t, position=idx, auto_progress=ap, auto_complete=ac)
                boards_qs = accessible_boards(user).select_related("owner", "section")
    today = timezone.localdate()
    my_cards = PlannerCard.objects.filter(board__in=boards_qs, archived=False).filter(models.Q(assignees=user) | models.Q(board__owner=user, board__visibility="personal")).distinct()
    my_day = [_card_dict(c) for c in my_cards.filter(models.Q(my_day_date=today) | models.Q(due_date__lte=today)).exclude(progress="completed")[:40]]
    secs = PlannerSection.objects.filter(models.Q(owner=user) | models.Q(is_shared=True, site_id__in=site_ids_for(user, "planner.view"))).distinct()
    users = [_user_dict(u) for u in User.objects.filter(is_active=True)[:200]]
    return JsonResponse({
        "today": today.isoformat(),
        "boards": [_board_dict(b, user, full=False) for b in boards_qs],
        "sections": [{"id": s.id, "name": s.name, "is_shared": s.is_shared, "position": s.position, "collapsed": s.collapsed} for s in secs],
        "my_day": my_day,
        "users": users,
        "can_manage": any(has_permission(user, "planner.manage", sid) for sid in site_ids_for(user, "planner.view")),
    })

@require_methods(["POST"])
@require_auth
def sections(request):
    body = _body(request)
    name = (body.get("name") or "").strip()
    if not name:
        raise Problem("name_required", 400)
    is_shared = bool(body.get("is_shared"))
    sids = site_ids_for(request.user, "planner.manage" if is_shared else "planner.view")
    if not sids:
        raise Problem("forbidden", 403)
    sec = PlannerSection.objects.create(site_id=body.get("site_id") or sids[0], owner=request.user, name=name, is_shared=is_shared, position=int(body.get("position") or 0))
    return JsonResponse({"id": sec.id, "name": sec.name, "is_shared": sec.is_shared, "position": sec.position, "collapsed": sec.collapsed}, status=201)

@require_methods(["PATCH", "DELETE"])
@require_auth
def section_detail(request, pk):
    sec = PlannerSection.objects.filter(pk=pk).first()
    if not sec or (sec.owner_id != request.user.id and not (sec.is_shared and has_permission(request.user, "planner.manage", sec.site_id))):
        raise Problem("not_found", 404)
    if request.method == "DELETE":
        sec.delete()
        return JsonResponse({"deleted": True})
    body = _body(request)
    for f in ("name", "position", "collapsed"):
        if f in body:
            setattr(sec, f, body[f])
    sec.save()
    return JsonResponse({"id": sec.id, "name": sec.name, "is_shared": sec.is_shared, "position": sec.position, "collapsed": sec.collapsed})

@require_methods(["GET", "POST"])
@require_auth
def boards(request):
    if request.method == "GET":
        return JsonResponse({"boards": [_board_dict(b, request.user) for b in accessible_boards(request.user)]})
    body = _body(request)
    title = (body.get("title") or "").strip()
    if not title:
        raise Problem("title_required", 400)
    vis = body.get("visibility") if body.get("visibility") in ("personal", "shared") else "personal"
    perm = "planner.manage" if vis == "shared" else "planner.view"
    sids = site_ids_for(request.user, perm)
    if not sids:
        raise Problem("forbidden", 403)
    site_id = body.get("site_id") if body.get("site_id") in sids else sids[0]
    with transaction.atomic():
        b = PlannerBoard.objects.create(
            site_id=site_id, owner=request.user, section_id=body.get("section_id"),
            title=title, description=body.get("description") or "", visibility=vis,
            background=body.get("background") or "linear-gradient(135deg,#0f172a,#1e3a8a)",
            icon=body.get("icon") or "kanban", is_template=bool(body.get("is_template")),
            labels_config=body.get("labels_config") or DEFAULT_LABELS,
            custom_fields_config=body.get("custom_fields_config") or [],
        )
        if vis == "shared":
            BoardMember.objects.create(board=b, user=request.user, role="manager")
        tpl_id = body.get("template_board_id")
        if tpl_id:
            src = get_board(request.user, tpl_id)
            bmap = {}
            for k in src.buckets.all():
                bmap[k.id] = PlannerBucket.objects.create(board=b, title=k.title, color=k.color, position=k.position, wip_limit=k.wip_limit, auto_progress=k.auto_progress, auto_complete=k.auto_complete)
            for c in src.cards.filter(archived=False, parent_card__isnull=True):
                nc = PlannerCard.objects.create(board=b, bucket=bmap[c.bucket_id], created_by=request.user, title=c.title, description=c.description, position=c.position, priority=c.priority, labels=c.labels, custom_values=c.custom_values, estimate_minutes=c.estimate_minutes)
                for idx, it in enumerate(c.checklist_items.all()):
                    CardChecklistItem.objects.create(card=nc, title=it.title, position=idx)
        else:
            for idx, (t, ap, ac) in enumerate([("To Do", "not_started", False), ("In Progress", "in_progress", False), ("Review", "", False), ("Done", "completed", True)]):
                PlannerBucket.objects.create(board=b, title=t, position=idx, auto_progress=ap, auto_complete=ac)
    return JsonResponse(_board_dict(b, request.user, full=True), status=201)

@require_methods(["GET", "PATCH", "DELETE"])
@require_auth
def board_detail(request, pk):
    b = get_board(request.user, pk)
    if request.method == "GET":
        return JsonResponse(_board_dict(b, request.user, full=True))
    body = _body(request)
    if request.method == "PATCH" and set(body.keys()) <= {"starred"}:
        if b.owner_id == request.user.id:
            b.starred = bool(body["starred"])
            b.save(update_fields=["starred"])
        else:
            BoardMember.objects.filter(board=b, user=request.user).update(starred=bool(body["starred"]))
        return JsonResponse(_board_dict(b, request.user))
    require_board_role(b, request.user, "manage")
    if request.method == "DELETE":
        b.delete()
        return JsonResponse({"deleted": True})
    for f in ("title", "description", "background", "icon", "archived", "is_template", "section_id", "labels_config", "custom_fields_config"):
        if f in body:
            setattr(b, f, body[f])
    b.revision += 1
    b.save()
    return JsonResponse(_board_dict(b, request.user, full=True))

@require_methods(["POST", "PATCH", "DELETE"])
@require_auth
def board_members(request, pk):
    b = get_board(request.user, pk)
    require_board_role(b, request.user, "manage")
    if b.visibility != "shared":
        raise Problem("personal_board_no_members", 400)
    body = _body(request)
    uid = body.get("user_id")
    if request.method == "DELETE":
        if uid == b.owner_id:
            raise Problem("cannot_remove_owner", 400)
        BoardMember.objects.filter(board=b, user_id=uid).delete()
    else:
        u = User.objects.filter(pk=uid).first()
        if not u:
            raise Problem("user_not_found", 404)
        role = body.get("role") if body.get("role") in ("manager", "member", "viewer") else "member"
        BoardMember.objects.update_or_create(board=b, user=u, defaults={"role": role})
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse(_board_dict(b, request.user, full=True))

@require_methods(["POST"])
@require_auth
def buckets(request, pk):
    b = get_board(request.user, pk)
    require_board_role(b, request.user, "edit")
    body = _body(request)
    title = (body.get("title") or "").strip()
    if not title:
        raise Problem("title_required", 400)
    k = PlannerBucket.objects.create(
        board=b, title=title, color=body.get("color") or "",
        position=int(body.get("position") if body.get("position") is not None else b.buckets.count()),
        wip_limit=int(body.get("wip_limit") or 0),
        auto_progress=body.get("auto_progress") or "", auto_complete=bool(body.get("auto_complete")),
    )
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse({"id": k.id, "title": k.title, "color": k.color, "position": k.position, "wip_limit": k.wip_limit, "auto_progress": k.auto_progress, "auto_complete": k.auto_complete}, status=201)

@require_methods(["PATCH", "DELETE"])
@require_auth
def bucket_detail(request, pk):
    k = PlannerBucket.objects.select_related("board").filter(pk=pk).first()
    if not k:
        raise Problem("not_found", 404)
    b = get_board(request.user, k.board_id)
    require_board_role(b, request.user, "edit")
    if request.method == "DELETE":
        fallback = b.buckets.exclude(pk=k.pk).first()
        if not fallback:
            raise Problem("cannot_delete_last_bucket", 400)
        k.cards.update(bucket=fallback)
        k.delete()
    else:
        body = _body(request)
        for f in ("title", "color", "position", "wip_limit", "auto_progress", "auto_complete"):
            if f in body:
                setattr(k, f, body[f])
        k.save()
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse(_board_dict(b, request.user, full=True))

def _parse_date(val):
    if not val:
        return None
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val)[:10])

@require_methods(["POST"])
@require_auth
def cards(request, pk):
    b = get_board(request.user, pk)
    require_board_role(b, request.user, "edit")
    body = _body(request)
    title = (body.get("title") or "").strip()
    if not title:
        raise Problem("title_required", 400)
    bucket = b.buckets.filter(pk=body.get("bucket_id")).first() or b.buckets.first()
    if not bucket:
        bucket = PlannerBucket.objects.create(board=b, title="To Do", position=0)
    c = PlannerCard.objects.create(
        board=b, bucket=bucket, parent_card_id=body.get("parent_card_id"),
        created_by=request.user, title=title, description=body.get("description") or "",
        position=int(body.get("position") if body.get("position") is not None else bucket.cards.count()),
        priority=body.get("priority") if body.get("priority") in ("urgent", "important", "medium", "low") else "medium",
        labels=body.get("labels") or [],
        start_date=_parse_date(body.get("start_date")), due_date=_parse_date(body.get("due_date")),
        estimate_minutes=int(body.get("estimate_minutes") or 0),
        my_day_date=_parse_date(body.get("my_day_date")),
    )
    if body.get("assignee_ids"):
        c.assignees.set(User.objects.filter(id__in=body["assignee_ids"]))
    _apply_bucket_rules(c)
    c.save()
    _log(c, request.user, f"Created card in {bucket.title}")
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse(_card_dict(c), status=201)

@require_methods(["PATCH", "DELETE"])
@require_auth
def card_detail(request, pk):
    c = PlannerCard.objects.select_related("board", "bucket").filter(pk=pk).first()
    if not c:
        raise Problem("not_found", 404)
    b = get_board(request.user, c.board_id)
    require_board_role(b, request.user, "edit")
    if request.method == "DELETE":
        c.delete()
        b.revision += 1
        b.save(update_fields=["revision"])
        return JsonResponse({"deleted": True})
    body = _body(request)
    for f in ("title", "description", "position", "progress", "priority", "labels", "custom_values", "repeat_rule", "cover_color", "cover_image", "show_description_on_card", "show_checklist_on_card", "show_attachments_on_card", "skip_bucket_rules", "estimate_minutes", "archived"):
        if f in body:
            setattr(c, f, body[f])
    for df in ("start_date", "due_date", "my_day_date"):
        if df in body:
            setattr(c, df, _parse_date(body[df]))
    if "due_time" in body:
        c.due_time = datetime.strptime(body["due_time"], "%H:%M").time() if body["due_time"] else None
    if "bucket_id" in body and body["bucket_id"] != c.bucket_id:
        nb = b.buckets.filter(pk=body["bucket_id"]).first()
        if nb:
            c.bucket = nb
            _apply_bucket_rules(c)
            _log(c, request.user, f"Moved to {nb.title}")
    if "assignee_ids" in body:
        c.assignees.set(User.objects.filter(id__in=body["assignee_ids"]))
    if "linked_card_ids" in body:
        c.linked_cards.set(b.cards.filter(id__in=body["linked_card_ids"]).exclude(pk=c.pk))
    if c.progress == "completed" and not c.completed_at:
        c.completed_at = timezone.now()
    elif c.progress != "completed":
        c.completed_at = None
    c.revision += 1
    c.save()
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse(_card_dict(c))

@require_methods(["POST"])
@require_auth
def card_action(request, pk, operation):
    c = PlannerCard.objects.select_related("board", "bucket").filter(pk=pk).first()
    if not c:
        raise Problem("not_found", 404)
    b = get_board(request.user, c.board_id)
    require_board_role(b, request.user, "edit")
    body = _body(request)
    if operation == "checklist":
        act = body.get("action") or "add"
        if act == "add":
            CardChecklistItem.objects.create(card=c, title=(body.get("title") or "Item").strip(), position=c.checklist_items.count())
        elif act == "toggle":
            it = c.checklist_items.filter(pk=body.get("id")).first()
            if it:
                it.is_done = not it.is_done
                it.save(update_fields=["is_done"])
        elif act == "update":
            it = c.checklist_items.filter(pk=body.get("id")).first()
            if it:
                if "title" in body:
                    it.title = body["title"]
                if "is_done" in body:
                    it.is_done = bool(body["is_done"])
                it.save()
        elif act == "delete":
            c.checklist_items.filter(pk=body.get("id")).delete()
    elif operation == "comment":
        txt = (body.get("body") or "").strip()
        if txt:
            CardComment.objects.create(card=c, author=request.user, body=txt)
            _log(c, request.user, "Added a comment")
    elif operation == "attachment":
        if body.get("delete_id"):
            c.attachments.filter(pk=body["delete_id"]).delete()
        else:
            CardAttachment.objects.create(card=c, name=(body.get("name") or "Attachment")[:250], url=body.get("url") or "", kind=body.get("kind") or "link", size_bytes=int(body.get("size_bytes") or 0), uploaded_by=request.user)
            _log(c, request.user, f"Attached {body.get('name') or 'file'}")
    elif operation == "timer":
        mode = body.get("mode") or "toggle"
        now = timezone.now()
        if c.active_timer_started_at and mode in ("stop", "toggle"):
            elapsed = max(1, int((now - c.active_timer_started_at).total_seconds()))
            c.logged_seconds += elapsed
            CardTimeLog.objects.create(card=c, user=request.user, seconds=elapsed, note=body.get("note") or "Focus timer")
            c.active_timer_started_at = None
            c.active_timer_user = None
            _log(c, request.user, f"Logged {elapsed // 60}m {elapsed % 60}s")
        elif not c.active_timer_started_at and mode in ("start", "toggle"):
            c.active_timer_started_at = now
            c.active_timer_user = request.user
        elif mode == "manual":
            sec = max(1, int(body.get("seconds") or 0))
            c.logged_seconds += sec
            CardTimeLog.objects.create(card=c, user=request.user, seconds=sec, note=body.get("note") or "Manual entry")
    elif operation == "duplicate":
        nc = PlannerCard.objects.create(board=b, bucket=c.bucket, created_by=request.user, title=f"{c.title} (Copy)", description=c.description, position=c.bucket.cards.count(), priority=c.priority, labels=c.labels, custom_values=c.custom_values, estimate_minutes=c.estimate_minutes)
        nc.assignees.set(c.assignees.all())
        for idx, it in enumerate(c.checklist_items.all()):
            CardChecklistItem.objects.create(card=nc, title=it.title, is_done=it.is_done, position=idx)
        return JsonResponse(_card_dict(nc), status=201)
    c.revision += 1
    c.save()
    b.revision += 1
    b.save(update_fields=["revision"])
    return JsonResponse(_card_dict(c))

@require_methods(["GET"])
@require_auth
def export_board(request, pk):
    b = get_board(request.user, pk)
    return JsonResponse({"format": "erpi-planner-v1", "exported_at": timezone.now().isoformat(), "board": _board_dict(b, request.user, full=True)})

@require_methods(["POST"])
@require_auth
def import_board(request):
    body = _body(request)
    payload = body.get("board") if isinstance(body.get("board"), dict) else body
    title = (payload.get("title") or "Imported Board").strip()
    vis = payload.get("visibility") if payload.get("visibility") in ("personal", "shared") else "personal"
    sids = site_ids_for(request.user, "planner.manage" if vis == "shared" else "planner.view")
    if not sids:
        raise Problem("forbidden", 403)
    with transaction.atomic():
        b = PlannerBoard.objects.create(site_id=sids[0], owner=request.user, title=title, description=payload.get("description") or "", visibility=vis, background=payload.get("background") or "linear-gradient(135deg,#0f172a,#1e3a8a)", labels_config=payload.get("labels_config") or DEFAULT_LABELS, custom_fields_config=payload.get("custom_fields_config") or [])
        if vis == "shared":
            BoardMember.objects.create(board=b, user=request.user, role="manager")
        bmap = {}
        for idx, k in enumerate(payload.get("buckets") or [{"title": "To Do"}]):
            bmap[k.get("id") or idx] = PlannerBucket.objects.create(board=b, title=k.get("title") or f"Bucket {idx+1}", color=k.get("color") or "", position=k.get("position", idx), wip_limit=int(k.get("wip_limit") or 0), auto_progress=k.get("auto_progress") or "", auto_complete=bool(k.get("auto_complete")))
        default_bucket = next(iter(bmap.values()))
        for idx, c in enumerate(payload.get("cards") or []):
            nc = PlannerCard.objects.create(board=b, bucket=bmap.get(c.get("bucket_id"), default_bucket), created_by=request.user, title=c.get("title") or f"Task {idx+1}", description=c.get("description") or "", position=c.get("position", idx), progress=c.get("progress") or "not_started", priority=c.get("priority") or "medium", labels=c.get("labels") or [], start_date=_parse_date(c.get("start_date")), due_date=_parse_date(c.get("due_date")), estimate_minutes=int(c.get("estimate_minutes") or 0))
            for cidx, it in enumerate(c.get("checklist") or []):
                CardChecklistItem.objects.create(card=nc, title=it.get("title") or "Item", is_done=bool(it.get("is_done")), position=cidx)
    return JsonResponse(_board_dict(b, request.user, full=True), status=201)


# ---------------------------------------------------------
# Work Groups, Roles (Manager / Observer / Member) & DB-only Internal Messaging
# ---------------------------------------------------------
def _group_role(group, user):
    if getattr(user, "is_superuser", False):
        return "manager"
    gm = WorkGroupMember.objects.filter(group=group, user=user).first()
    return gm.role if gm else None


def _group_dict(g, user, with_messages=False):
    my_role = _group_role(g, user)
    members = [
        {
            "id": m.id,
            "role": m.role,
            "user": _user_dict(m.user),
        }
        for m in g.members.select_related("user").all()
    ]
    data = {
        "id": g.id,
        "handle": g.handle,
        "name": g.name,
        "description": g.description,
        "site_id": g.site_id,
        "linked_board_id": g.linked_board_id,
        "project_id": g.project_id,
        "my_role": my_role,
        "can_manage": my_role == "manager",
        "can_post": my_role in ("manager", "member"),
        "is_observer": my_role == "observer",
        "members": members,
        "member_count": len(members),
    }
    if with_messages:
        msgs = g.messages.select_related("sender").all()[:60]
        data["messages"] = [
            {
                "id": msg.id,
                "body": msg.body,
                "mentions": msg.mentions or [],
                "is_pinned": msg.is_pinned,
                "created_at": msg.created_at.isoformat(),
                "sender": _user_dict(msg.sender),
            }
            for msg in reversed(list(msgs))
        ]
    return data


@require_methods(["GET", "POST"])
def work_groups(request):
    if not request.user.is_authenticated:
        raise Problem("unauthorized", 401)
    sids = site_ids_for(request.user, "planner.view")
    if not sids:
        raise Problem("forbidden", 403)

    if request.method == "GET":
        qs = WorkGroup.objects.filter(site_id__in=sids, is_active=True).prefetch_related("members__user")
        if not request.user.is_superuser:
            qs = qs.filter(members__user=request.user).distinct()
        site_users = [
            _user_dict(u)
            for u in User.objects.filter(is_active=True).order_by("username")
            if has_permission(u, "planner.view", sids[0])
        ]
        return JsonResponse({
            "groups": [_group_dict(g, request.user, with_messages=False) for g in qs],
            "site_users": site_users,
        })

    body = _json(request)
    name = (body.get("name") or "").strip()
    raw_handle = (body.get("handle") or name).strip().lower().lstrip("@")
    handle = "".join(ch if (ch.isalnum() or ch in "-_.") else "-" for ch in raw_handle).strip("-")[:60]
    if not name or not handle:
        raise Problem("name_and_handle_required", 400)
    if WorkGroup.objects.filter(handle=handle).exists():
        raise Problem("handle_already_exists", 409)

    with transaction.atomic():
        g = WorkGroup.objects.create(
            site_id=sids[0],
            handle=handle,
            name=name[:140],
            description=(body.get("description") or "").strip(),
            created_by=request.user,
            linked_board_id=body.get("linked_board_id") or None,
            project_id=body.get("project_id") or None,
        )
        WorkGroupMember.objects.create(group=g, user=request.user, role="manager")
    return JsonResponse(_group_dict(g, request.user, with_messages=True), status=201)



@require_methods(["GET", "PATCH", "DELETE"])
def work_group_detail(request, pk):
    if not request.user.is_authenticated:
        raise Problem("unauthorized", 401)
    g = get_object_or_404(WorkGroup, pk=pk, is_active=True)
    role = _group_role(g, request.user)
    if not role:
        raise Problem("forbidden", 403)

    if request.method == "GET":
        return JsonResponse(_group_dict(g, request.user, with_messages=True))

    if role != "manager":
        raise Problem("forbidden", 403)

    if request.method == "DELETE":
        g.is_active = False
        g.save(update_fields=["is_active"])
        return JsonResponse({"deleted": True})

    body = _json(request)
    if "name" in body and (body["name"] or "").strip():
        g.name = body["name"].strip()[:140]
    if "description" in body:
        g.description = (body["description"] or "").strip()
    g.save()
    return JsonResponse(_group_dict(g, request.user, with_messages=True))


@require_methods(["POST", "DELETE"])
def work_group_members(request, pk):
    if not request.user.is_authenticated:
        raise Problem("unauthorized", 401)
    g = get_object_or_404(WorkGroup, pk=pk, is_active=True)
    if _group_role(g, request.user) != "manager":
        raise Problem("forbidden", 403)

    body = _json(request)
    uid = int(body.get("user_id") or 0)
    target_user = get_object_or_404(User, pk=uid, is_active=True)

    if request.method == "DELETE":
        if WorkGroupMember.objects.filter(group=g, role="manager").count() <= 1 and WorkGroupMember.objects.filter(group=g, user=target_user, role="manager").exists():
            raise Problem("cannot_remove_last_manager", 400)
        WorkGroupMember.objects.filter(group=g, user=target_user).delete()
        return JsonResponse(_group_dict(g, request.user, with_messages=True))

    new_role = body.get("role") if body.get("role") in ("manager", "observer", "member") else "member"
    gm, created = WorkGroupMember.objects.get_or_create(group=g, user=target_user, defaults={"role": new_role})
    if not created:
        if gm.role == "manager" and new_role != "manager" and WorkGroupMember.objects.filter(group=g, role="manager").count() <= 1:
            raise Problem("cannot_demote_last_manager", 400)
        gm.role = new_role
        gm.save(update_fields=["role"])
    dispatch_mentions(f"@{target_user.username}", request.user, kind="work_group", object_id=g.id, event_prefix="group_added")
    return JsonResponse(_group_dict(g, request.user, with_messages=True))



@require_methods(["POST"])
def work_group_messages(request, pk):
    if not request.user.is_authenticated:
        raise Problem("unauthorized", 401)
    g = get_object_or_404(WorkGroup, pk=pk, is_active=True)
    role = _group_role(g, request.user)
    if role not in ("manager", "member"):
        raise Problem("observers_cannot_post", 403)

    body = _json(request)
    text = (body.get("body") or "").strip()
    if not text:
        raise Problem("message_body_required", 400)

    msg = InternalMessage.objects.create(
        group=g,
        sender=request.user,
        body=text,
        card_id=body.get("card_id") or None,
    )
    group_users = [m.user for m in g.members.select_related("user").all()]
    notified_ids = dispatch_mentions(
        text,
        request.user,
        kind="work_group_msg",
        object_id=msg.id,
        event_prefix="group_message",
        extra_users=group_users,
    )
    msg.mentions = notified_ids
    msg.save(update_fields=["mentions"])
    return JsonResponse(_group_dict(g, request.user, with_messages=True), status=201)


@require_methods(["POST"])
def sync_projects_endpoint(request):
    if not request.user.is_authenticated:
        raise Problem("unauthorized", 401)
    synced = sync_all_projects()
    return JsonResponse({"synced_projects": synced})
