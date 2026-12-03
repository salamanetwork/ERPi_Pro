import html
import mimetypes
import os
import re
import uuid
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from backbone.http import Problem, body, endpoint, require, string
from backbone.models import ExperienceNotice
from planner.models import InternalMessage, InternalMessageReceipt, WorkGroup, WorkGroupMember

MODULE = "internal_messaging"
MENTION_RE = re.compile(r"@([A-Za-z0-9_.-]+)")
TAG_RE = re.compile(r"<[^>]+>")
ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "mark", "span",
    "ul", "ol", "li", "blockquote", "code", "pre", "a", "h3", "h4", "div", "img",
}
ALLOWED_ATTRS = {
    "a": {"href", "target", "rel"},
    "span": {"style", "class"},
    "mark": {"style", "class"},
    "div": {"style"},
    "p": {"style"},
    "img": {"alt", "style", "data-att-idx"},
}
SAFE_STYLE_RE = re.compile(
    r"^\s*(color|background-color|text-align|font-weight|font-style|text-decoration|max-width|max-height|border-radius|margin|display)\s*:\s*[a-zA-Z0-9#(),.%\s-]+\s*;?\s*$",
    re.IGNORECASE,
)


def _max_upload_mb() -> int:
    try:
        val = int(getattr(settings, "INTERNAL_MSG_MAX_UPLOAD_MB", os.environ.get("INTERNAL_MSG_MAX_UPLOAD_MB", 10)))
        return min(100, max(1, val))
    except (TypeError, ValueError):
        return 10


def _private_storage_root() -> str:
    custom = getattr(settings, "INTERNAL_MSG_PRIVATE_ROOT", None)
    if custom:
        return str(custom)
    base_dir = getattr(settings, "BASE_DIR", "/tmp")
    return os.path.join(str(base_dir), "private_internal_messaging")



def _sanitize_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    cleaned = re.sub(r"<(script|style|iframe|object|embed|link|meta)[^>]*>.*?</\1>", "", raw_html, flags=re.I | re.S)

    def _repl(match):
        full_tag = match.group(0)
        closing = full_tag.startswith("</")
        name_m = re.match(r"^</?\s*([a-zA-Z0-9]+)", full_tag)
        if not name_m:
            return ""
        tag = name_m.group(1).lower()
        if tag not in ALLOWED_TAGS:
            return ""
        if closing:
            if tag in ("br", "img"):
                return ""
            return f"</{tag}>"
        if tag == "br":
            return "<br>"
        attrs_out = []
        for attr_m in re.finditer(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', full_tag):
            attr_name = attr_m.group(1).lower()
            attr_val = attr_m.group(2) if attr_m.group(2) is not None else (attr_m.group(3) or "")
            if attr_name.startswith("on") or attr_name not in ALLOWED_ATTRS.get(tag, set()):
                continue
            if attr_name == "href":
                href_v = attr_val.strip()
                if not (href_v.startswith("https://") or href_v.startswith("http://") or href_v.startswith("/")):
                    continue
                attrs_out.append(f'href="{html.escape(href_v, quote=True)}"')
            elif attr_name == "target":
                if attr_val in ("_blank", "_self"):
                    attrs_out.append(f'target="{attr_val}"')
            elif attr_name == "rel":
                attrs_out.append('rel="noopener noreferrer"')
            elif attr_name == "class":
                safe_cls = " ".join(c for c in attr_val.split() if re.match(r"^[a-zA-Z0-9_-]+$", c))
                if safe_cls:
                    attrs_out.append(f'class="{safe_cls}"')
            elif attr_name == "style":
                parts = [p.strip() for p in attr_val.split(";") if p.strip()]
                good_parts = [p for p in parts if SAFE_STYLE_RE.match(p)]
                if good_parts:
                    attrs_out.append(f'style="{html.escape("; ".join(good_parts), quote=True)}"')
            elif attr_name in ("alt", "data-att-idx"):
                attrs_out.append(f'{attr_name}="{html.escape(attr_val[:160], quote=True)}"')
        suffix = " " + " ".join(attrs_out) if attrs_out else ""
        return f"<{tag}{suffix}>"

    out = re.sub(r"</?\s*[a-zA-Z0-9]+[^>]*>", _repl, cleaned)
    return out.strip()


def _html_to_text(raw_html: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.I)
    txt = re.sub(r"</(p|div|li|h3|h4|blockquote|pre)>", "\n", txt, flags=re.I)
    txt = TAG_RE.sub("", txt)
    txt = html.unescape(txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def _user_brief(u):
    if not u:
        return None
    full = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
    return {
        "id": u.pk,
        "username": u.get_username(),
        "display_name": full or u.get_username(),
    }



def _extract_mentions(text: str, raw_html: str = "") -> list[str]:
    blob = f"{text or ''} {_html_to_text(raw_html or '')}"
    handles = []
    for m in MENTION_RE.findall(blob):
        h = f"@{m.strip()}"
        if h not in handles:
            handles.append(h)
    return handles


def _resolve_mention_user_ids(handles: list[str], sender_id: int) -> set[int]:
    User = get_user_model()
    uids = set()
    for h_raw in (handles or []):
        if not isinstance(h_raw, str):
            continue
        handle = h_raw.lstrip("@").strip()
        if not handle:
            continue
        u = User.objects.filter(username__iexact=handle, is_active=True).exclude(pk=sender_id).first()
        if u:
            uids.add(u.pk)
        g = WorkGroup.objects.filter(handle__iexact=handle).first()
        if g:
            for m_uid in WorkGroupMember.objects.filter(group=g).exclude(user_id=sender_id).values_list("user_id", flat=True):
                uids.add(m_uid)
    return uids


def _recipient_user_ids(msg: InternalMessage) -> set[int]:
    uids = set()
    if msg.recipient_id and msg.recipient_id != msg.sender_id:
        uids.add(msg.recipient_id)
    for uid in msg.recipients.exclude(pk=msg.sender_id).values_list("pk", flat=True):
        uids.add(uid)
    if msg.group_id:
        for uid in WorkGroupMember.objects.filter(group_id=msg.group_id).exclude(user_id=msg.sender_id).values_list("user_id", flat=True):
            uids.add(uid)
    uids.update(_resolve_mention_user_ids(msg.mentions or [], msg.sender_id))
    return uids


def _user_can_access_message(msg: InternalMessage, user, my_group_ids: set[int] | None = None) -> bool:
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False):
        return True
    if msg.sender_id == user.pk or msg.recipient_id == user.pk:
        return True
    if msg.recipients.filter(pk=user.pk).exists():
        return True
    if msg.group_id:
        if my_group_ids is not None:
            if msg.group_id in my_group_ids:
                return True
        elif WorkGroupMember.objects.filter(group_id=msg.group_id, user=user).exists():
            return True
    uname = (user.get_username() or "").lower()
    if uname:
        handles = [h.lower() for h in (msg.mentions or [])]
        if f"@{uname}" in handles or f"@{uname}" in (msg.body or "").lower():
            return True
    return False



def _decorate_attachments(msg_id: int, raw_att) -> list[dict]:
    if not isinstance(raw_att, list):
        return []
    out = []
    for idx, item in enumerate(raw_att):
        if not isinstance(item, dict) or not item.get("token"):
            continue
        protected_url = f"/api/internal-messaging/{msg_id}/attachment/{idx}"
        out.append({
            "index": idx,
            "name": str(item.get("name") or "attachment")[:160],
            "url": protected_url,
            "mime": str(item.get("mime") or "application/octet-stream")[:100],
            "size": int(item.get("size") or 0),
            "is_image": bool(item.get("is_image")),
        })
    return out


def _msg_payload(m: InternalMessage, current_user):
    receipts_qs = list(m.receipts.select_related("user").order_by("read_at"))
    read_map = {r.user_id: r for r in receipts_qs}
    expected_ids = _recipient_user_ids(m)
    is_sender = (m.sender_id == current_user.pk)

    if is_sender:
        if expected_ids:
            is_read = expected_ids.issubset(set(read_map.keys()))
        else:
            is_read = True
    else:
        is_read = current_user.pk in read_map

    read_by = [
        {
            "user": _user_brief(r.user),
            "read_at": r.read_at.isoformat(),
        }
        for r in receipts_qs
    ]

    recips = [_user_brief(u) for u in m.recipients.all()]
    if not recips and m.recipient_id:
        recips = [_user_brief(m.recipient)]

    return {
        "id": m.id,
        "group_id": m.group_id,
        "group_name": m.group.name if m.group_id else None,
        "group_handle": m.group.handle if m.group_id else None,
        "sender": _user_brief(m.sender),
        "recipient": _user_brief(m.recipient) if m.recipient_id else (recips[0] if recips else None),
        "recipients": recips,
        "priority": m.priority or "normal",
        "body": m.body,
        "body_html": m.body_html or "",
        "attachments": _decorate_attachments(m.id, m.attachments),
        "mentions": m.mentions if isinstance(m.mentions, list) else [],
        "is_pinned": bool(m.is_pinned),
        "is_read": is_read,
        "read_by": read_by,
        "can_edit": is_sender,
        "can_delete": is_sender or bool(getattr(current_user, "is_superuser", False)),
        "edited_at": m.edited_at.isoformat() if m.edited_at else None,
        "created_at": m.created_at.isoformat(),
    }



def _fuzzy_match(needle: str, haystack: str) -> bool:
    q = (needle or "").strip().lower().lstrip("@")
    if not q:
        return True
    h = (haystack or "").lower()
    if q in h:
        return True
    qi = 0
    for ch in h:
        if qi < len(q) and ch == q[qi]:
            qi += 1
    return qi == len(q)


def _visible_messages_qs(user, my_group_ids: list[int]):
    uname = (user.get_username() or "").strip()
    q_expr = (
        Q(sender=user)
        | Q(recipient=user)
        | Q(recipients=user)
        | Q(group_id__in=my_group_ids)
    )
    if uname:
        q_expr = q_expr | Q(mentions__icontains=f"@{uname}") | Q(body__icontains=f"@{uname}")
    return (
        InternalMessage.objects.filter(q_expr)
        .select_related("sender", "recipient", "group")
        .prefetch_related("recipients", "receipts__user")
        .distinct()
        .order_by("-is_pinned", "-created_at", "-id")
    )



@never_cache
@endpoint("GET", "POST", module=MODULE)
def index(request):
    user = request.user
    require(user, "internal_messaging.view")
    User = get_user_model()
    my_group_ids = list(WorkGroupMember.objects.filter(user=user).values_list("group_id", flat=True))

    if request.method == "GET":
        all_items = list(_visible_messages_qs(user, my_group_ids)[:400])
        read_msg_ids = set(
            InternalMessageReceipt.objects.filter(
                user=user, message_id__in=[x.id for x in all_items]
            ).values_list("message_id", flat=True)
        )

        def _item_unread(msg: InternalMessage) -> bool:
            if msg.sender_id == user.pk:
                return False
            return msg.id not in read_msg_ids

        counts = {
            "all": len(all_items),
            "unread": sum(1 for x in all_items if _item_unread(x)),
            "important": sum(1 for x in all_items if (x.priority in ("important", "urgent") or x.is_pinned)),
            "sent": sum(1 for x in all_items if x.sender_id == user.pk),
            "attachments": sum(1 for x in all_items if isinstance(x.attachments, list) and len(x.attachments) > 0),
        }

        flt = (request.GET.get("filter") or "all").strip().lower()
        q = (request.GET.get("q") or "").strip()
        try:
            page = max(1, int(request.GET.get("page") or "1"))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(5, int(request.GET.get("page_size") or "12")))
        except ValueError:
            page_size = 12

        filtered = []
        for m in all_items:
            if flt == "unread" and not _item_unread(m):
                continue
            if flt == "important" and not (m.priority in ("important", "urgent") or m.is_pinned):
                continue
            if flt == "sent" and m.sender_id != user.pk:
                continue
            if flt == "attachments" and not (isinstance(m.attachments, list) and len(m.attachments) > 0):
                continue
            if flt == "direct" and m.group_id:
                continue
            if flt == "group" and not m.group_id:
                continue

            if q:
                recip_names = " ".join(r.get_username() for r in m.recipients.all())
                blob = " ".join([
                    m.body or "",
                    _html_to_text(m.body_html or ""),
                    m.sender.get_username() if m.sender else "",
                    f"{getattr(m.sender, 'first_name', '')} {getattr(m.sender, 'last_name', '')}",
                    m.recipient.get_username() if m.recipient else "",
                    recip_names,
                    m.group.name if m.group else "",
                    m.group.handle if m.group else "",
                    m.priority or "",
                    " ".join(m.mentions or []),
                ])
                if not _fuzzy_match(q, blob):
                    continue
            filtered.append(m)


        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size)
        if page > total_pages:
            page = total_pages
        start = (page - 1) * page_size
        page_items = filtered[start:start + page_size]

        groups = [
            {"id": g.id, "name": g.name, "handle": g.handle}
            for g in WorkGroup.objects.filter(Q(id__in=my_group_ids) | Q(created_by=user)).distinct().order_by("name")
        ]
        users = [_user_brief(u) for u in User.objects.filter(is_active=True).order_by("username")[:250]]
        return {
            "messages": [_msg_payload(m, user) for m in page_items],
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            },
            "counts": counts,
            "max_upload_mb": _max_upload_mb(),
            "groups": groups,
            "users": users,
        }

    require(user, "internal_messaging.send")
    data = body(request)
    raw_html = (data.get("body_html") or "").strip()
    text = (data.get("body") or "").strip()
    if raw_html and not text:
        text = _html_to_text(raw_html)
    if not text:
        text = string(data, "body", 8000)
    if len(text) > 8000:
        raise Problem("validation_error", 400, field="body")

    clean_html = _sanitize_html(raw_html)[:24000] if raw_html else ""
    priority = (data.get("priority") or "normal").strip().lower()
    if priority not in ("normal", "important", "urgent"):
        priority = "normal"


    raw_att = data.get("attachments")
    attachments = []
    if isinstance(raw_att, list):
        for item in raw_att[:10]:
            if isinstance(item, dict) and item.get("token"):
                tok = str(item.get("token"))
                if re.match(r"^[a-f0-9]{32}(\.[a-zA-Z0-9]{1,10})?$", tok):
                    attachments.append({
                        "name": str(item.get("name") or "attachment")[:160],
                        "token": tok,
                        "mime": str(item.get("mime") or "application/octet-stream")[:100],
                        "size": int(item.get("size") or 0),
                        "is_image": bool(item.get("is_image")),
                    })

    group_id = data.get("group_id")
    raw_group_ids = data.get("group_ids")
    raw_recip_ids = data.get("recipient_ids")
    recipient_id = data.get("recipient_id")

    recip_ids_list: list[int] = []
    if isinstance(raw_recip_ids, list):
        for x in raw_recip_ids:
            try:
                ix = int(x)
                if ix not in recip_ids_list:
                    recip_ids_list.append(ix)
            except (TypeError, ValueError):
                pass
    if recipient_id and not recip_ids_list:
        try:
            recip_ids_list.append(int(recipient_id))
        except (TypeError, ValueError):
            pass

    group = None
    primary_recipient = None
    valid_recipients = []
    notify_users = set()

    grp_ids_list: list[int] = []
    if isinstance(raw_group_ids, list):
        for gx in raw_group_ids:
            try:
                igx = int(gx)
                if igx not in grp_ids_list:
                    grp_ids_list.append(igx)
            except (TypeError, ValueError):
                pass
    if group_id and not grp_ids_list:
        try:
            grp_ids_list.append(int(group_id))
        except (TypeError, ValueError):
            pass

    if grp_ids_list:
        found_groups = list(WorkGroup.objects.filter(pk__in=grp_ids_list))
        if not found_groups:
            raise Problem("not_found", 404, field="group_id")
        for g_obj in found_groups:
            mem = WorkGroupMember.objects.filter(group=g_obj, user=user).first()
            if not mem or mem.role == "observer":
                raise Problem("forbidden", 403)
            for uid in WorkGroupMember.objects.filter(group=g_obj).exclude(user=user).values_list("user_id", flat=True):
                notify_users.add(uid)
        group = found_groups[0]
    elif recip_ids_list:
        found = list(User.objects.filter(pk__in=recip_ids_list, is_active=True))
        if not found:
            raise Problem("not_found", 404, field="recipient_ids")
        valid_recipients = found
        primary_recipient = found[0]
        for u_obj in found:
            if u_obj.pk != user.pk:
                notify_users.add(u_obj.pk)


    mentions = _extract_mentions(text, raw_html)
    notify_users.update(_resolve_mention_user_ids(mentions, user.pk))

    if not group and not valid_recipients and not notify_users:
        raise Problem("recipient_required", 400)

    msg = InternalMessage.objects.create(
        group=group,
        sender=user,
        recipient=primary_recipient,
        priority=priority,
        body=text,
        body_html=clean_html,
        attachments=attachments,
        mentions=mentions,
        is_pinned=(priority == "urgent"),
    )
    if valid_recipients:
        msg.recipients.set(valid_recipients)

    for uid in notify_users:
        ExperienceNotice.objects.get_or_create(
            user_id=uid,
            key=f"internal_msg:{msg.id}:{uid}",
            defaults={
                "kind": "internal_message",
                "object_id": msg.id,
                "event": "urgent_message" if priority == "urgent" else ("important_message" if priority == "important" else ("mentioned" if mentions else "message")),
            },
        )
    return _msg_payload(msg, user)



@never_cache
@endpoint("PATCH", "DELETE", module=MODULE)
def detail(request, msg_id: int):
    user = request.user
    require(user, "internal_messaging.view")
    msg = InternalMessage.objects.filter(pk=msg_id).select_related("sender", "recipient", "group").first()
    if not msg:
        raise Problem("not_found", 404)

    if request.method == "DELETE":
        if msg.sender_id != user.pk and not getattr(user, "is_superuser", False):
            raise Problem("forbidden", 403)
        ExperienceNotice.objects.filter(kind="internal_message", object_id=msg.id).delete()
        msg.delete()
        return {"deleted": True, "id": msg_id}

    if msg.sender_id != user.pk:
        raise Problem("forbidden", 403)
    require(user, "internal_messaging.send")
    data = body(request)

    if "body_html" in data:
        raw_html = (data.get("body_html") or "").strip()
        msg.body_html = _sanitize_html(raw_html)[:24000] if raw_html else ""
        if "body" not in data and raw_html:
            msg.body = _html_to_text(raw_html)[:8000]
    if "body" in data:
        new_body = (data.get("body") or "").strip()
        if not new_body:
            raise Problem("validation_error", 400, field="body")
        msg.body = new_body[:8000]
    if "priority" in data:
        pr = (data.get("priority") or "normal").strip().lower()
        if pr in ("normal", "important", "urgent"):
            msg.priority = pr
            msg.is_pinned = (pr == "urgent")
    if "attachments" in data and isinstance(data.get("attachments"), list):
        existing_by_url = {f"/api/internal-messaging/{msg.id}/attachment/{i}": a for i, a in enumerate(msg.attachments or [])}
        kept = []
        for item in data.get("attachments")[:10]:
            if isinstance(item, dict):
                if item.get("token"):
                    kept.append(item)
                elif item.get("url") in existing_by_url:
                    kept.append(existing_by_url[item["url"]])
        msg.attachments = kept

    msg.mentions = _extract_mentions(msg.body, msg.body_html)
    msg.edited_at = timezone.now()
    msg.save(update_fields=["body", "body_html", "priority", "is_pinned", "attachments", "mentions", "edited_at"])

    for uid in _resolve_mention_user_ids(msg.mentions, user.pk):
        ExperienceNotice.objects.get_or_create(
            user_id=uid,
            key=f"internal_msg:{msg.id}:{uid}",
            defaults={
                "kind": "internal_message",
                "object_id": msg.id,
                "event": "mentioned",
            },
        )
    return _msg_payload(msg, user)



@never_cache
@endpoint("POST", module=MODULE)
def bulk_action(request):
    user = request.user
    require(user, "internal_messaging.view")
    data = body(request)
    action = (data.get("action") or "").strip().lower()
    raw_ids = data.get("ids") or []
    ids = []
    if isinstance(raw_ids, list):
        for x in raw_ids:
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                pass
    if not ids:
        raise Problem("validation_error", 400, field="ids")
    if action not in ("mark_read", "mark_unread", "delete"):
        raise Problem("validation_error", 400, field="action")

    my_group_ids = set(WorkGroupMember.objects.filter(user=user).values_list("group_id", flat=True))
    msgs = list(InternalMessage.objects.filter(pk__in=ids).select_related("sender", "recipient", "group"))
    affected = 0
    skipped = 0

    for m in msgs:
        if not _user_can_access_message(m, user, my_group_ids):
            skipped += 1
            continue
        if action == "mark_read":
            InternalMessageReceipt.objects.get_or_create(message=m, user=user)
            affected += 1
        elif action == "mark_unread":
            InternalMessageReceipt.objects.filter(message=m, user=user).delete()
            affected += 1
        elif action == "delete":
            if m.sender_id == user.pk or getattr(user, "is_superuser", False):
                ExperienceNotice.objects.filter(kind="internal_message", object_id=m.id).delete()
                m.delete()
                affected += 1
            else:
                skipped += 1

    return {"ok": True, "action": action, "affected": affected, "skipped": skipped}



@never_cache
@endpoint("POST", module=MODULE)
def mark_read(request, msg_id: int):
    user = request.user
    require(user, "internal_messaging.view")
    my_group_ids = set(WorkGroupMember.objects.filter(user=user).values_list("group_id", flat=True))
    msg = InternalMessage.objects.filter(pk=msg_id).select_related("sender", "recipient", "group").first()
    if not msg or not _user_can_access_message(msg, user, my_group_ids):
        raise Problem("not_found", 404)

    InternalMessageReceipt.objects.get_or_create(message=msg, user=user)
    return _msg_payload(msg, user)


@never_cache
@endpoint("POST", module=MODULE)
def mark_all_read(request):
    user = request.user
    require(user, "internal_messaging.view")
    my_group_ids = list(WorkGroupMember.objects.filter(user=user).values_list("group_id", flat=True))
    incoming = list(_visible_messages_qs(user, my_group_ids).exclude(sender=user).values_list("id", flat=True))
    for mid in incoming:
        InternalMessageReceipt.objects.get_or_create(message_id=mid, user=user)
    return {"ok": True, "marked": len(incoming)}


@never_cache
@endpoint("POST", module=MODULE)
def upload_attachment(request):
    user = request.user
    require(user, "internal_messaging.send")
    f = request.FILES.get("file")
    if not f:
        raise Problem("file_required", 400, field="file")
    max_bytes = _max_upload_mb() * 1024 * 1024
    if f.size > max_bytes:
        raise Problem("file_too_large", 400, field="file")

    ext = os.path.splitext(f.name or "")[1].lower()[:12]
    allowed_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".txt", ".csv", ".xlsx", ".docx"}
    if ext not in allowed_exts:
        raise Problem("unsupported_file_type", 400, field="file")

    root_dir = _private_storage_root()
    os.makedirs(root_dir, exist_ok=True)
    token = f"{uuid.uuid4().hex}{ext}"
    full_path = os.path.join(root_dir, token)
    with open(full_path, "wb") as dest:
        for chunk in f.chunks():
            dest.write(chunk)

    mime = (getattr(f, "content_type", "") or mimetypes.guess_type(f.name or "")[0] or "application/octet-stream")[:100]
    is_image = mime.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    return {
        "name": (f.name or "attachment")[:160],
        "token": token,
        "mime": mime,
        "size": int(f.size),
        "is_image": is_image,
    }



@never_cache
@endpoint("GET", module=MODULE)
def download_attachment(request, msg_id: int, att_index: int):
    user = request.user
    require(user, "internal_messaging.view")
    msg = InternalMessage.objects.filter(pk=msg_id).select_related("sender", "recipient", "group").prefetch_related("recipients").first()
    if not msg:
        raise Problem("not_found", 404)

    my_group_ids = set(WorkGroupMember.objects.filter(user=user).values_list("group_id", flat=True))
    if not _user_can_access_message(msg, user, my_group_ids):
        raise Problem("forbidden", 403)

    atts = msg.attachments if isinstance(msg.attachments, list) else []
    if att_index < 0 or att_index >= len(atts):
        raise Problem("not_found", 404)

    item = atts[att_index]
    token = str(item.get("token") or "")
    if not re.match(r"^[a-f0-9]{32}(\.[a-zA-Z0-9]{1,10})?$", token):
        raise Problem("not_found", 404)

    full_path = os.path.abspath(os.path.join(_private_storage_root(), token))
    root_abs = os.path.abspath(_private_storage_root())
    if not full_path.startswith(root_abs + os.sep) or not os.path.isfile(full_path):
        raise Problem("not_found", 404)

    mime = item.get("mime") or mimetypes.guess_type(item.get("name") or token)[0] or "application/octet-stream"
    disp_name = os.path.basename(str(item.get("name") or token)).replace('"', "_")
    resp = FileResponse(open(full_path, "rb"), content_type=mime)
    disposition = "inline" if item.get("is_image") or mime == "application/pdf" or mime.startswith("text/") else "attachment"
    resp["Content-Disposition"] = f'{disposition}; filename="{disp_name}"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
