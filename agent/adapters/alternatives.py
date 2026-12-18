"""Next best connection for a delayed watched train.

Live: the same Apify actor as the delay source (jungle_synthesizer/deutsche-bahn-timetable-scraper), an A->B
journey search departing now (input fields origin, destination, date, time, maxItems; output fields
train_type, train_number, carrier, departure_time, arrival_time, transfers; docs read 2026-12-18).
Fallback: fixtures/alternatives/seed-N.json, which is synthetic and labelled "Sample data".
We do not know where the train is now, so the search starts at the ticket's departure station.
Never invents a connection: no result means "stay on" only.
"""

from __future__ import annotations

import json
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from adapters import apify_delay
from adapters.registry import delay_provider

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "alternatives"
VIENNA = ZoneInfo("Europe/Vienna")
LONG_DISTANCE = {"RJ", "RJX", "IC", "EC", "ICE", "D", "NJ", "EN", "EC_IC"}
_jobs: dict[str, Future] = {}


def _hhmm(moment: datetime) -> str:
    return moment.astimezone(VIENNA).strftime("%H:%M")


def _operator(carrier: str) -> str:
    text = (carrier or "").lower()
    if "bundesbahnen" in text or "öbb" in text or "oebb" in text:
        return "oebb"
    if "db " in f"{text} " or "deutsche bahn" in text or "fernverkehr" in text:
        return "db"
    return text or "unknown"


def _station(name) -> str:
    text = str(name or "").lower().replace("hauptbahnhof", "hbf")
    return "".join(ch for ch in text if ch.isalnum())


def coverage(option: dict, fields: dict) -> str:
    """EU 2021/782 rerouting under comparable conditions. Which trains a ticket covers is unverified per operator."""
    same_operator = option.get("operator") == fields.get("operator")
    long_distance = any(c.upper() in LONG_DISTANCE for c in option.get("categories") or [])
    same_route = _station(option.get("from")) == _station(fields.get("origin")) and _station(
        option.get("to")
    ) == _station(fields.get("destination"))
    if same_operator and long_distance and same_route:
        return "Likely covered by your ticket; confirm with staff (unverified)."
    return "May need staff approval (unverified)."


def _search(fields: dict, now: datetime) -> list[dict]:
    local = now.astimezone(VIENNA)
    body = {
        "origin": fields["origin"],
        "destination": fields["destination"],
        "date": local.strftime("%Y-%m-%d"),
        "time": local.strftime("%H:%M"),
        "fareClass": "2",
        "includeLocalTrains": True,
        "maxItems": 8,
    }
    run = apify_delay._call("POST", f"{apify_delay.API}/actors/{apify_delay.ACTOR}/runs?waitForFinish=60", body)["data"]
    while run["status"] in {"READY", "RUNNING"}:
        run = apify_delay._call("GET", f"{apify_delay.API}/actor-runs/{run['id']}?waitForFinish=60")["data"]
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run['status'].lower()}")
    items = apify_delay._call("GET", f"{apify_delay.API}/datasets/{run['defaultDatasetId']}/items?clean=1")
    options = []
    for item in items:
        if item.get("cancelled") or not item.get("departure_time") or not item.get("arrival_time"):
            continue
        category = str(item.get("train_type") or "").upper()
        options.append(
            {
                "train": f"{item.get('train_type') or ''} {item.get('train_number') or ''}".strip(),
                "operator": _operator(str(item.get("carrier") or "")),
                "categories": [category] if category else [],
                "from": item.get("origin_station") or fields["origin"],
                "to": item.get("destination_station") or fields["destination"],
                "departure_at": apify_delay._local(item["departure_time"]).isoformat(),
                "arrival_at": apify_delay._local(item["arrival_time"]).isoformat(),
                "transfers": int(item.get("transfers") or 0),
            }
        )
    return options


def start(ticket_id: str, fields: dict, now: datetime) -> None:
    """Start the live search when the alert fires (Apify mode, real trains only)."""
    if delay_provider() != "apify" or fields.get("seed") is not None:
        return
    job = _jobs.get(ticket_id)
    if job is None or (job.done() and job.exception() is not None):
        _jobs[ticket_id] = apify_delay._pool.submit(_search, fields, now)


def _sample(fields: dict) -> dict | None:
    seed = fields.get("seed")
    path = FIXTURES / f"seed-{seed}.json"
    if seed is None or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def find(ticket_id: str, fields: dict, *, delay_minutes: int, now: datetime, wait_seconds: float) -> dict:
    """At most 2 options that arrive before staying on, plus "stay on". Never blocks past wait_seconds."""
    stay_arrival = datetime.fromisoformat(fields["scheduled_arrival_at"]) + timedelta(minutes=delay_minutes)
    stay = {"choice": "stay", "arrival_at": stay_arrival.isoformat(), "label": f"Stay on: arrives about {_hhmm(stay_arrival)}"}
    options: list[dict] = []
    note = ""
    job = _jobs.get(ticket_id)
    if job is not None:
        try:
            options = job.result(timeout=wait_seconds)
            label = f"source: Apify, captured {_hhmm(now)}"
            source = "apify"
        except FutureTimeout:
            return {"ok": False, "status": "searching", "stay_on": stay, "options": [],
                    "summary": "Still searching for a faster connection. Staying on is always possible."}
        except Exception as exc:  # search failed: say so, offer stay on
            note = f"The connection search failed ({exc}). "
            options, source, label = [], "failed", ""
    else:
        sample = _sample(fields)
        if sample:
            options = sample["options"]
            source = "sample"
            label = f"{sample['label']}, captured {_hhmm(datetime.fromisoformat(sample['captured_at']))}"
        else:
            source, label = "none", ""
    own = "".join(ch for ch in str(fields.get("train_number") or "") if ch.isdigit())
    usable = []
    for option in options:
        departs = datetime.fromisoformat(option["departure_at"])
        arrives = datetime.fromisoformat(option["arrival_at"])
        digits = "".join(ch for ch in option["train"] if ch.isdigit())
        if departs < now or arrives >= stay_arrival or (own and digits == own):
            continue
        usable.append(
            dict(
                option,
                choice=f"switch:{len(usable)}",
                coverage=coverage(option, fields),
                source_label=label,
                summary=f"the {option['train']} at {_hhmm(departs)} gets you to {option['to']} at {_hhmm(arrives)}",
            )
        )
    usable.sort(key=lambda o: (o["arrival_at"], o["transfers"]))
    usable = usable[:2]
    for index, option in enumerate(usable):
        option["choice"] = f"switch:{index}"
    if usable:
        summary = f"{note}There's a faster option: {usable[0]['summary']}."
    else:
        summary = f"{note}I found no faster connection, so staying on is the best option."
    return {"ok": True, "status": source, "options": usable, "stay_on": stay, "source_label": label, "summary": summary}
