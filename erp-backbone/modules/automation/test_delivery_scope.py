from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.db import transaction
from django.test import TransactionTestCase

from backbone.models import Site
from bi_analytics.models import KpiThreshold
from .events import handle_event
from .models import WebhookSubscription, WebhookDeliveryLog
from .services import attempt_webhook_delivery, enqueue_and_deliver_webhooks, retry_pending_webhooks


class DeliveryScope(TransactionTestCase):
    def setUp(self):
        self.a = Site.objects.create(name="East")
        self.b = Site.objects.create(name="West")
        for site in (self.a, self.b, None):
            WebhookSubscription.objects.create(
                site=site, name="Hook", event_topic="test", target_url="https://example.org", secret_token="test",
            )

    def queue(self, site=None):
        return enqueue_and_deliver_webhooks("test", {"value": 1}, "one", site_id=site)

    def test_global_only(self):
        self.assertEqual([job.subscription.site_id for job in self.queue()], [None])

    def test_site_and_global_only(self):
        self.assertEqual({job.subscription.site_id for job in self.queue(self.a.pk)}, {None, self.a.pk})

    def test_duplicate_event(self):
        self.queue()
        self.queue()
        self.assertEqual(WebhookDeliveryLog.objects.count(), 1)

    def test_sender_runs_outside_transaction(self):
        states = []
        def sender(*args):
            states.append(transaction.get_connection().in_atomic_block)
            return 204, ""
        with transaction.atomic():
            attempt_webhook_delivery(self.queue()[0], transport=sender)
            self.assertFalse(states)
        self.assertEqual(states, [False])

    def test_rollback_does_not_send(self):
        sender = Mock()
        with transaction.atomic():
            attempt_webhook_delivery(self.queue()[0], transport=sender)
            transaction.set_rollback(True)
        sender.assert_not_called()
        self.assertFalse(WebhookDeliveryLog.objects.exists())

    def test_lease_blocks_second_sender(self):
        job = self.queue()[0]
        second = Mock()
        def first(*args):
            attempt_webhook_delivery(job, transport=second)
            return 200, ""
        attempt_webhook_delivery(job, transport=first)
        second.assert_not_called()
        self.assertEqual(job.status, "delivered")

    def test_delivered_is_terminal(self):
        job = self.queue()[0]
        sender = Mock(return_value=(204, ""))
        attempt_webhook_delivery(job, transport=sender)
        attempt_webhook_delivery(job, transport=sender, manual=True)
        sender.assert_called_once()

    def test_retry_delay(self):
        sender = Mock(return_value=(503, ""))
        retry = self.queue()[0]
        attempt_webhook_delivery(retry, transport=sender)
        self.assertEqual(retry.status, "retrying")
        self.assertIsNotNone(retry.next_retry_at)
        self.assertEqual(retry_pending_webhooks(transport=sender), 0)

    def test_disabled_endpoint(self):
        job = self.queue()[0]
        WebhookSubscription.objects.update(is_active=False)
        sender = Mock()
        attempt_webhook_delivery(job, transport=sender)
        sender.assert_not_called()

    def test_dead_letter_and_manual_replay(self):
        job = self.queue()[0]
        WebhookSubscription.objects.update(max_retries=1)
        sender = Mock(side_effect=[TimeoutError("sensitive"), (200, "")])
        attempt_webhook_delivery(job, transport=sender)
        self.assertEqual(job.status, "dead_letter")
        self.assertNotIn("sensitive", job.error_message)
        attempt_webhook_delivery(job, transport=sender, manual=True)
        self.assertEqual(job.status, "delivered")
        self.assertEqual(sender.call_args_list[0].args[-1], sender.call_args_list[1].args[-1])

    def test_unknown_scope_fails_closed(self):
        with self.assertRaises(ValueError):
            handle_event(SimpleNamespace(module="unknown", event="posted"))

    def test_threshold_scope(self):
        threshold = KpiThreshold.objects.create(metric_key="cash_balance", threshold_value=1)
        event = SimpleNamespace(module="bi_analytics", event="bi.threshold.breached", pk=9,
                                object_id=threshold.pk, key=f"bi.threshold.breached:{threshold.pk}:{self.a.pk}:2026-01-01")
        with patch("automation.events.dispatch_event") as dispatch:
            handle_event(event)
        self.assertEqual(dispatch.call_args.kwargs["site_id"], self.a.pk)

    def test_same_event_identifier_at_two_sites(self):
        from .services import dispatch_event
        for site in (self.a, self.b):
            dispatch_event("test", {}, "local-1", site_id=site.pk)
        self.assertEqual(WebhookDeliveryLog.objects.filter(subscription__site=None).count(), 2)

    def test_payload_cannot_assign_its_own_site(self):
        from .services import dispatch_event
        dispatch_event("test", {"site_id": self.b.pk}, "local-1", site_id=self.a.pk)
        for job in WebhookDeliveryLog.objects.all():
            self.assertEqual(job.payload["site_id"], self.a.pk)
