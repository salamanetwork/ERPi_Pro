from bi_analytics.models import ExecutiveSnapshot, KpiThreshold
from .services import dispatch_event


def handle_event(event_row):
    topic = f"{event_row.module}.{event_row.event}"
    if topic == "bi_analytics.bi.snapshot.generated":
        site_id = ExecutiveSnapshot.objects.get(pk=event_row.object_id).site_id
    elif topic == "bi_analytics.bi.threshold.breached":
        # A global threshold can be evaluated for one specific site.
        prefix = f"bi.threshold.breached:{event_row.object_id}:"
        if not event_row.key.startswith(prefix):
            raise ValueError("Missing threshold event scope")
        site_key, _, day = event_row.key[len(prefix):].partition(":")
        if not site_key.isdecimal() or not day:
            raise ValueError("Invalid threshold event scope")
        site_id = int(site_key) or None
        threshold = KpiThreshold.objects.get(pk=event_row.object_id)
        if threshold.site_id is not None and site_id != threshold.site_id:
            raise ValueError("Threshold scope mismatch")
    else:
        raise ValueError("No trusted scope resolver for this event")
    payload = {
        "outbox_id": event_row.pk,
        "module": event_row.module,
        "event": event_row.event,
        "object_id": event_row.object_id,
        "key": event_row.key,
    }
    dispatch_event(
        event_topic=topic,
        payload=payload,
        event_id=f"outbox-{event_row.pk}",
        site_id=site_id,
        chain_depth=1,
    )
