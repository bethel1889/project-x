"""Live arrival delays from Apify actor jungle_synthesizer/deutsche-bahn-timetable-scraper.

Docs read 2026-12-18: https://apify.com/jungle_synthesizer/deutsche-bahn-timetable-scraper and
https://docs.apify.com/api/v2 (POST /v2/actors/:actorId/runs, GET /v2/actor-runs/:runId with
waitForFinish <= 60, GET /v2/datasets/:datasetId/items).
Observed on a real run: an A->B journey search (Wien Hbf -> München Hbf works, ~30 s), times are
local without a zone, and *_realtime fields are empty strings when DB has no live data (always
for past days). A delay is returned only from a realtime arrival; otherwise we say so.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ACTOR = "jungle_synthesizer~deutsche-bahn-timetable-scraper"
API = "https://api.apify.com/v2"
VIENNA = ZoneInfo("Europe/Vienna")  # Europe/Vienna and Europe/Berlin share an offset.
RUN_LIMIT_SECONDS = 150
MATCH_WINDOW_MINUTES = 5

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="apify")
_jobs: dict[tuple, Future] = {}
_started: dict[tuple, float] = {}


def _token() -> str:
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIFY_TOKEN is not set")
    return token


def _call(method: str, url: str, body: dict | None = None):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=75) as response:
        return json.loads(response.read())


def _local(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=VIENNA)
    return moment


def _key(fields: dict) -> tuple | None:
    try:
        departure = _local(fields["departure_at"]).astimezone(VIENNA)
    except (KeyError, TypeError, ValueError):
        return None
    if not fields.get("origin") or not fields.get("destination"):
        return None
    return (fields["origin"], fields["destination"], departure.strftime("%Y-%m-%d"), departure.strftime("%H:%M"))


def _run(key: tuple) -> list[dict]:
    origin, destination, day, clock = key
    hour, minute = clock.split(":")
    # Search a little earlier so the ticket's own train is inside the result window.
    start = f"{max(int(hour) - 1, 0):02d}:{minute}"
    body = {
        "origin": origin,
        "destination": destination,
        "date": day,
        "time": start,
        "fareClass": "2",
        "includeLocalTrains": True,
        "maxItems": 12,
    }
    began = time.monotonic()
    run = _call("POST", f"{API}/actors/{ACTOR}/runs?waitForFinish=60", body)["data"]
    while run["status"] in {"READY", "RUNNING"}:
        if time.monotonic() - began > RUN_LIMIT_SECONDS:
            raise TimeoutError("Apify run took too long")
        run = _call("GET", f"{API}/actor-runs/{run['id']}?waitForFinish=60")["data"]
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run['status'].lower()}")
    return _call("GET", f"{API}/datasets/{run['defaultDatasetId']}/items?clean=1")


def start(fields: dict, *, max_age_seconds: float | None = None) -> bool:
    """Start (or reuse) the Apify run for this trip. Returns False if the ticket lacks route or time.

    A finished run is reused unless it failed or is older than max_age_seconds (for watched trains).
    """
    key = _key(fields)
    if key is None:
        return False
    job = _jobs.get(key)
    stale = (
        job is not None
        and job.done()
        and max_age_seconds is not None
        and time.monotonic() - _started.get(key, 0) > max_age_seconds
    )
    if job is None or stale or (job.done() and job.exception() is not None):
        _jobs[key] = _pool.submit(_run, key)
        _started[key] = time.monotonic()
    return True


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def pick(items: list[dict], fields: dict) -> dict | None:
    """The journey for this ticket: same train number, else departure within a few minutes."""
    number = _digits(fields.get("train_number"))
    departure = _local(fields["departure_at"])
    if number:
        for item in items:
            if _digits(item.get("train_number")) == number:
                return item
    best, gap = None, None
    for item in items:
        try:
            planned = _local(item["departure_time"])
        except (KeyError, TypeError, ValueError):
            continue
        minutes = abs((planned - departure).total_seconds()) / 60
        if minutes <= MATCH_WINDOW_MINUTES and (gap is None or minutes < gap):
            best, gap = item, minutes
    return best


def reading(items: list[dict], fields: dict, now: datetime) -> dict:
    item = pick(items, fields)
    if item is None:
        return {"status": "no_match", "summary": "Apify found no matching train on this route and time."}
    train = f"{item.get('train_type') or ''} {item.get('train_number') or ''}".strip()
    if item.get("cancelled"):
        return {"status": "cancelled", "train": train, "summary": f"DB lists {train} as cancelled."}
    actual = item.get("arrival_time_realtime")
    if not actual or not item.get("arrival_time"):
        return {
            "status": "no_realtime",
            "train": train,
            "summary": f"Apify found {train}, but DB has no live arrival data for it.",
        }
    minutes = round((_local(actual) - _local(item["arrival_time"])).total_seconds() / 60)
    return {
        "status": "live",
        "train": train,
        "delay_minutes": max(minutes, 0),
        "source": "live",
        "captured_at": now.astimezone(timezone.utc).isoformat(),
    }


def fetch(fields: dict, *, wait_seconds: float, now: datetime | None = None) -> dict:
    """Wait up to wait_seconds for this trip's run. Never blocks past that."""
    now = now or datetime.now(timezone.utc)
    if not start(fields):
        return {"status": "no_ticket_time", "summary": "The ticket has no route or departure time for a live check."}
    job = _jobs[_key(fields)]
    try:
        items = job.result(timeout=wait_seconds)
    except FutureTimeout:
        return {"status": "checking", "summary": "Still checking the live delay with Apify."}
    except Exception as exc:  # network, auth, actor failure
        return {"status": "failed", "summary": f"The live delay check failed: {exc}."}
    return reading(items, fields, now)
