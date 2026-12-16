from django.contrib.auth import get_user_model
from django.test import TestCase

from automation.models import AutomationExecutionLog, AutomationRule
from automation.services import dispatch_event, evaluate_predicate
from backbone.models import Assignment, ExperienceNotice, Role, Site


class WorkflowAutomationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("auto_admin")
        self.site = Site.objects.create(name="Jebel Ali Plant")
        self.other_site = Site.objects.create(name="Northern Hub")
        self.client.force_login(self.user)

    def _permit(self, *perms, site=None):
        role = Role.objects.create(name=" / ".join(perms), permissions=list(perms))
        Assignment.objects.create(user=self.user, role=role, site=site)

    def test_safe_predicate_evaluator(self):
        payload = {"amount": "75000.50", "customer": {"tier": "VIP"}, "tags": ["urgent", "export"]}
        cond = {
            "all": [
                {"field": "amount", "op": "gt", "value": 50000},
                {"field": "customer.tier", "op": "eq", "value": "VIP"},
                {"not": {"field": "status", "op": "eq", "value": "void"}},
            ]
        }
        self.assertTrue(evaluate_predicate(cond, payload))
        self.assertFalse(evaluate_predicate({"field": "amount", "op": "lt", "value": 1000}, payload))

    def test_rule_execution_idempotency_and_loop_guard(self):
        self._permit("automation.view", "automation.manage", "automation.execute", site=self.site)
        rule = AutomationRule.objects.create(
            site=self.site,
            name="Large Invoice Notification",
            event_topic="sales.document.posted",
            conditions={"field": "amount", "op": "gte", "value": 50000},
            actions=[
                {"type": "notice", "target_permission": "automation.view", "event_label": "high_value_invoice"},
                {"type": "emit_event", "event": "automation.high_value.flagged"},
            ],
            max_chain_depth=2,
        )

        # 1. Trigger matching event
        logs = dispatch_event(
            "sales.document.posted",
            {"object_id": 501, "amount": 65000},
            event_id="evt-501",
            site_id=self.site.pk,
            chain_depth=1,
        )
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].status, "matched")
        self.assertTrue(ExperienceNotice.objects.filter(user=self.user, event="high_value_invoice").exists())

        # 2. Idempotency: re-dispatching same event_id does not duplicate notice or execution
        logs_dup = dispatch_event(
            "sales.document.posted",
            {"object_id": 501, "amount": 65000},
            event_id="evt-501",
            site_id=self.site.pk,
            chain_depth=1,
        )
        self.assertEqual(logs_dup[0].pk, logs[0].pk)
        self.assertEqual(ExperienceNotice.objects.filter(user=self.user, event="high_value_invoice").count(), 1)

        # 3. Loop prevention: chain_depth > max_chain_depth is blocked
        logs_loop = dispatch_event(
            "sales.document.posted",
            {"object_id": 502, "amount": 90000},
            event_id="evt-502",
            site_id=self.site.pk,
            chain_depth=3,
        )
        self.assertEqual(logs_loop[0].status, "blocked_loop")

    def test_automation_api_governance_and_scoping(self):
        self._permit("automation.view", "automation.manage", "automation.execute", site=self.site)

        # Reject disallowed GL mutation action
        r_bad = self.client.post(
            "/api/automation/rules",
            {
                "site_id": self.site.pk,
                "name": "Illegal GL Mutator",
                "event_topic": "sales.document.posted",
                "actions": [{"type": "post_gl_entry"}],
            },
            content_type="application/json",
        )
        self.assertEqual(r_bad.status_code, 400)

        # Reject rule creation on unauthorized site
        r_forb = self.client.post(
            "/api/automation/rules",
            {
                "site_id": self.other_site.pk,
                "name": "Other Site Rule",
                "event_topic": "sales.document.posted",
                "actions": [{"type": "notice"}],
            },
            content_type="application/json",
        )
        self.assertEqual(r_forb.status_code, 403)

        # Create valid rule & run dry-run simulation
        r_ok = self.client.post(
            "/api/automation/rules",
            {
                "site_id": self.site.pk,
                "name": "VIP Order Rule",
                "event_topic": "sales.document.posted",
                "conditions": {"field": "amount", "op": "gt", "value": 10000},
                "actions": [{"type": "notice"}],
            },
            content_type="application/json",
        )
        self.assertEqual(r_ok.status_code, 201)

        r_sim = self.client.post(
            "/api/automation/trigger",
            {
                "site_id": self.site.pk,
                "event_topic": "sales.document.posted",
                "payload": {"amount": 25000},
                "dry_run": True,
            },
            content_type="application/json",
        )
        self.assertEqual(r_sim.status_code, 200)
        self.assertTrue(r_sim.json()["results"][0]["matched"])
