import json
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from backbone.validation import Problem
from planner.models import PlannerBoard, PlannerCard

User = get_user_model()


def _ensure_default_site():
    for model in apps.get_models():
        if model.__name__ == "Site" and model._meta.app_label != "sites":
            existing = model.objects.first()
            if existing:
                return existing
            defaults = {}
            for field in model._meta.fields:
                if field.primary_key or field.has_default() or field.null or getattr(field, "blank", False):
                    continue
                if field.name in ("code", "slug", "key"):
                    defaults[field.name] = "MAIN"
                elif field.name in ("name", "title", "label"):
                    defaults[field.name] = "Main Site"
                elif field.get_internal_type() in ("CharField", "TextField"):
                    defaults[field.name] = "default"
                elif field.get_internal_type() == "BooleanField":
                    defaults[field.name] = True
            return model.objects.create(**defaults)
    return None


def _grant_planner_view(user, site):
    from backbone.models import Role, Assignment
    role, _ = Role.objects.get_or_create(
        name="PlannerViewer",
        defaults={"permissions": ["planner.view", "planner.edit"]},
    )
    Assignment.objects.get_or_create(user=user, role=role, site=site)


class PlannerModuleTests(TestCase):
    def setUp(self):
        self.site = _ensure_default_site()
        self.owner = User.objects.create_superuser(
            username="planner_owner",
            email="owner@example.com",
            password="StrongPassword123!",
        )
        self.member = User.objects.create_user(
            username="planner_member",
            email="member@example.com",
            password="StrongPassword123!",
        )
        _grant_planner_view(self.member, self.site)
        self.client = Client()
        self.client.force_login(self.owner)

    def _post_json(self, url, payload, client=None):
        c = client or self.client
        return c.post(url, data=json.dumps(payload), content_type="application/json")

    def _patch_json(self, url, payload, client=None):
        c = client or self.client
        return c.patch(url, data=json.dumps(payload), content_type="application/json")

    def test_bootstrap_and_personal_board_lifecycle(self):
        boot = self.client.get("/api/planner/bootstrap")
        self.assertEqual(boot.status_code, 200)

        # Validation: title is required
        with self.assertRaises(Problem) as ctx:
            self._post_json("/api/planner/boards", {"visibility": "personal"})
        self.assertEqual(ctx.exception.status, 400)

        # Create personal board (creates 4 default buckets)
        res = self._post_json(
            "/api/planner/boards",
            {"title": "Engineering Sprint", "visibility": "personal"},
        )
        self.assertEqual(res.status_code, 201, res.content)
        board = res.json()
        board_id = board["id"]
        self.assertEqual(board["title"], "Engineering Sprint")
        self.assertEqual(len(board["buckets"]), 4)

        todo_bucket = board["buckets"][0]
        done_bucket = board["buckets"][-1]

        # Add custom bucket
        bk_res = self._post_json(
            f"/api/planner/boards/{board_id}/buckets",
            {"title": "Blocked", "color": "#ef4444", "wip_limit": 3},
        )
        self.assertEqual(bk_res.status_code, 201, bk_res.content)

        # Create card in To Do bucket
        card_res = self._post_json(
            f"/api/planner/boards/{board_id}/cards",
            {
                "bucket_id": todo_bucket["id"],
                "title": "Calibrate DP Transmitter",
                "priority": "high",
            },
        )
        self.assertEqual(card_res.status_code, 201, card_res.content)
        card_id = card_res.json()["id"]

        # Move card to Done bucket -> auto_complete rule updates bucket & progress
        move_res = self._patch_json(
            f"/api/planner/cards/{card_id}",
            {"bucket_id": done_bucket["id"]},
        )
        self.assertEqual(move_res.status_code, 200, move_res.content)
        db_card = PlannerCard.objects.get(pk=card_id)
        self.assertEqual(db_card.bucket_id, done_bucket["id"])

        # Delete board cleanly
        del_res = self.client.delete(f"/api/planner/boards/{board_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(PlannerBoard.objects.filter(pk=board_id).exists())

    def test_focus_timer_and_export_import(self):
        board = self._post_json(
            "/api/planner/boards",
            {"title": "Timer & Export Board", "visibility": "personal"},
        ).json()
        board_id = board["id"]
        bucket_id = board["buckets"][0]["id"]

        card = self._post_json(
            f"/api/planner/boards/{board_id}/cards",
            {"bucket_id": bucket_id, "title": "Inspect Boiler Feedwater Loop"},
        ).json()
        card_id = card["id"]

        # Start and stop focus timer
        t_start = self._post_json(f"/api/planner/cards/{card_id}/timer_start", {})
        self.assertEqual(t_start.status_code, 200, t_start.content)

        t_stop = self._post_json(f"/api/planner/cards/{card_id}/timer_stop", {})
        self.assertEqual(t_stop.status_code, 200, t_stop.content)

        # Export board JSON
        exp = self.client.get(f"/api/planner/boards/{board_id}/export?format=json")
        self.assertEqual(exp.status_code, 200, exp.content)
        exported_data = exp.json()

        # Import board JSON as a new board
        imp = self._post_json("/api/planner/import", exported_data)
        self.assertIn(imp.status_code, (200, 201), imp.content)
        self.assertGreaterEqual(PlannerBoard.objects.count(), 2)

    def test_shared_board_access_control(self):
        shared = self._post_json(
            "/api/planner/boards",
            {"title": "Plant Maintenance Team", "visibility": "shared"},
        ).json()
        board_id = shared["id"]

        # Uninvited user cannot view shared board
        other_client = Client()
        other_client.force_login(self.member)
        with self.assertRaises(Problem) as ctx:
            other_client.get(f"/api/planner/boards/{board_id}")
        self.assertIn(ctx.exception.status, (403, 404))

        # Invite member with member role
        add_mem = self._post_json(
            f"/api/planner/boards/{board_id}/members",
            {"user_id": self.member.id, "role": "member"},
        )
        self.assertEqual(add_mem.status_code, 200, add_mem.content)

        allowed = other_client.get(f"/api/planner/boards/{board_id}")
        self.assertEqual(allowed.status_code, 200, allowed.content)
