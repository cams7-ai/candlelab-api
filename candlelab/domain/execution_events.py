"""Ordered event envelopes; each engine chooses timestamps, prices and reasons."""


def append_event(events, kind, side, anchor, at, **details):
    seq = len(events) + 1
    item = {
        "id": f"event-{seq}",
        "seq": seq,
        "kind": kind,
        "side": side,
        "open_time_ms": anchor,
        "occurred_at_ms": at,
        **details,
    }
    events.append(item)
    return item
