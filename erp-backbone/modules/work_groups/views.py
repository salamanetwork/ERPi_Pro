import re
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from backbone.http import Problem, body, endpoint, require, string
from backbone.models import ExperienceNotice, Site
from planner.models import InternalMessage, PlannerBoard, WorkGroup, WorkGroupMember

MODULE = "work_groups"
MENTION_RE = re.compile(r"@([A-Za-z0-9_.-]+)")


def _user_brief(u):
    if not u:
        return None
    full = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
    return {
        "id": u.pk,
        "username": u.get_username(),
        "display_name": full or u.get_username(),
    }


def _group_payload(g, include_details=False):
    members_qs = g.members.select_related("user").all()
    data = {
        "id": g.id,
        "handle": g.handle,
        "name": g.name,
        "description": g.description,
        "linked_board_id": g.linked_board_id,
        "linked_board_title": g.linked_board.title if g.linked_board_id else None,
        "project_id": g.project_id,
        "is_active": g.is_active,
        "member_count": members_qs.count(),
        "created_by": _user_brief(g.created_by),
        "created_at": g.created_at.isoformat(),
    }
    if include_details:
        data["members"] = [
            {
                "id": m.id,
                "user": _user_brief(m.user),
                "role": m.role,
                "added_at": m.added_at.isoformat(),
            }
            for m in members_qs
        ]
        msgs = g.messages.select_related("sender").order_by("-created_at", "-id")[:50]
        data["messages"] = [
            {
                "id": msg.id,
                "sender": _user_brief(msg.sender),
                "body": msg.body,
                "mentions": msg.mentions or [],
                "is_pinned": msg.is_pinned,
                "created_at": msg.created_at.isoformat(),
            }
            for msg in reversed(list(msgs))
        ]
    return data



def _resolve_site(request):
    site = getattr(request, "site", None)
    if site:
        return site
    return Site.objects.order_by("id").first()


def _accessible_group(user, pk):
    g = WorkGroup.objects.select_related("created_by", "linked_board").filter(pk=pk).first()
    if not g:
        raise Problem("not_found", status=404)
    if g.created_by_id == user.id or g.members.filter(user=user).exists() or getattr(user, "is_superuser", False):
        return g
    raise Problem("forbidden", status=403)


@never_cache
@endpoint("GET", "POST", module=MODULE)
def index(request):
    user = request.user
    require(user, "work_groups.view")
    User = get_user_model()

    if request.method == "GET":
        qs = (
            WorkGroup.objects.select_related("created_by", "linked_board")
            .filter(Q(created_by=user) | Q(members__user=user))
            .distinct()
            .order_by("name", "id")
        )
        users = [_user_brief(u) for u in User.objects.filter(is_active=True).order_by("username")[:200]]
        boards = [{"id": b.id, "title": b.title} for b in PlannerBoard.objects.order_by("title")[:100]]
        return {
            "groups": [_group_payload(g, include_details=True) for g in qs],
            "users": users,
            "boards": boards,
        }

    require(user, "work_groups.manage")
    data = body(request)
    name = string(data, "name", 140)
    raw_handle = (data.get("handle") or slugify(name) or "group").strip().lstrip("@")
    base_handle = slugify(raw_handle)[:56] or "group"
    handle = base_handle
    idx = 2
    while WorkGroup.objects.filter(handle=handle).exists():
        handle = f"{base_handle}-{idx}"
        idx += 1

    site = _resolve_site(request)
    if not site:
        raise Problem("site_required", status=400)

    board_id = data.get("linked_board_id")
    board = PlannerBoard.objects.filter(pk=board_id).first() if board_id else None

    g = WorkGroup.objects.create(
        site=site,
        handle=handle,
        name=name,
        description=(data.get("description") or "").strip()[:2000],
        created_by=user,
        linked_board=board,
        project_id=data.get("project_id") or None,
    )
    WorkGroupMember.objects.get_or_create(group=g, user=user, defaults={"role": "manager"})
    return _group_payload(g, include_details=True)



@never_cache
@endpoint("GET", "PATCH", "DELETE", module=MODULE)
def detail(request, pk):
    user = request.user
    require(user, "work_groups.view")
    g = _accessible_group(user, pk)

    if request.method == "GET":
        return _group_payload(g, include_details=True)

    require(user, "work_groups.manage")
    if request.method == "DELETE":
        g.delete()
        return {"deleted": True, "id": pk}

    data = body(request)
    if "name" in data and str(data["name"]).strip():
        g.name = string(data, "name", 140)
    if "description" in data:
        g.description = (data.get("description") or "").strip()[:2000]
    if "is_active" in data:
        g.is_active = bool(data["is_active"])
    if "linked_board_id" in data:
        bid = data.get("linked_board_id")
        g.linked_board = PlannerBoard.objects.filter(pk=bid).first() if bid else None
    g.save()
    return _group_payload(g, include_details=True)


@never_cache
@endpoint("POST", "DELETE", module=MODULE)
def members(request, pk):
    user = request.user
    require(user, "work_groups.manage")
    g = _accessible_group(user, pk)
    User = get_user_model()
    data = body(request)

    target_user_id = data.get("user_id")
    if not target_user_id:
        raise Problem("user_required", status=400)

    if request.method == "DELETE":
        WorkGroupMember.objects.filter(group=g, user_id=target_user_id).delete()
        return _group_payload(g, include_details=True)

    target_user = User.objects.filter(pk=target_user_id, is_active=True).first()
    if not target_user:
        raise Problem("not_found", status=404)

    role = data.get("role") if data.get("role") in ("manager", "observer", "member") else "member"
    member, created = WorkGroupMember.objects.update_or_create(
        group=g,
        user=target_user,
        defaults={"role": role},
    )
    if target_user.id != user.id:
        ExperienceNotice.objects.update_or_create(
            user=target_user,
            key=f"work_group:{g.id}:member:{target_user.id}",
            defaults={
                "kind": "work_group",
                "object_id": g.id,
                "event": f"added:{role}",
            },
        )
    return _group_payload(g, include_details=True)



@never_cache
@endpoint("POST", module=MODULE)
def messages(request, pk):
    user = request.user
    require(user, "work_groups.edit")
    g = _accessible_group(user, pk)
    data = body(request)
    text = string(data, "body", 4000)

    mentions = list(dict.fromkeys(MENTION_RE.findall(text)))
    msg = InternalMessage.objects.create(
        group=g,
        sender=user,
        body=text,
        mentions=mentions,
    )

    member_user_ids = set(g.members.values_list("user_id", flat=True))
    if g.created_by_id:
        member_user_ids.add(g.created_by_id)
    member_user_ids.discard(user.id)

    for uid in member_user_ids:
        ExperienceNotice.objects.update_or_create(
            user_id=uid,
            key=f"work_group_msg:{msg.id}",
            defaults={
                "kind": "work_group_msg",
                "object_id": g.id,
                "event": "message",
            },
        )

    return _group_payload(g, include_details=True)
