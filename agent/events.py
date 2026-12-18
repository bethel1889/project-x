"""UI events published on the LiveKit text topic projectx.events."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from uuid import uuid4

log = logging.getLogger("projectx.events")

TOPIC = "projectx.events"


def make_event(
    *,
    type: str,
    name: str,
    label: str,
    data: dict,
    sponsor: str | None = None,
    status: str = "done",
    parent_id: str | None = None,
) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "id": str(uuid4()),
        "parent_id": parent_id,
        "type": type,
        "name": name,
        "sponsor": sponsor,
        "label": label,
        "data": data,
        "status": status,
        "started_at": now,
        "ended_at": now,
    }


async def publish(room, event: dict) -> None:
    try:
        await room.local_participant.send_text(json.dumps(event), topic=TOPIC)
    except Exception:
        log.exception("could not publish %s", event.get("name"))
