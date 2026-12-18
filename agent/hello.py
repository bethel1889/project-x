"""Connection check used by the hello-world tool. No network, no model."""

import json


def connection_status() -> dict:
    return {
        "ok": True,
        "summary": "Project X is connected and can hear you.",
    }


def connection_status_json() -> str:
    return json.dumps(connection_status())
