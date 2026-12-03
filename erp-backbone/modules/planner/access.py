from django.db.models import Q
from backbone.access import has_permission
from backbone.http import Problem
from .models import BoardMember, PlannerBoard

MODULE = "planner"

def accessible_boards(user):
    if not user or not user.is_authenticated:
        return PlannerBoard.objects.none()
    return PlannerBoard.objects.filter(
        Q(owner=user) | Q(visibility="shared", members__user=user)
    ).distinct()

def get_board(user, pk):
    b = PlannerBoard.objects.select_related("owner", "site", "section").filter(pk=pk).first()
    if not b:
        raise Problem("not_found", 404)
    if b.owner_id == user.id:
        return b
    if b.visibility == "shared" and BoardMember.objects.filter(board=b, user=user).exists():
        return b
    raise Problem("forbidden", 403)

def require_board_role(board, user, min_role="view"):
    if board.owner_id == user.id:
        return "manager"
    if board.visibility != "shared":
        raise Problem("forbidden", 403)
    m = BoardMember.objects.filter(board=board, user=user).first()
    if not m:
        raise Problem("forbidden", 403)
    rank = {"viewer": 1, "member": 2, "manager": 3}
    req = {"view": 1, "viewer": 1, "edit": 2, "member": 2, "manage": 3, "manager": 3}.get(min_role, 1)
    if rank.get(m.role, 0) < req:
        raise Problem("forbidden", 403)
    return m.role
