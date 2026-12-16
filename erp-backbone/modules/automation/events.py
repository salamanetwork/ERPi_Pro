from .services import dispatch_event


def handle_event(event_row):
    topic = f"{event_row.module}.{event_row.event}"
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
        site_id=None,
        chain_depth=1,
    )
