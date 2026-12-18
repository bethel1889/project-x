"""Contract test for the Apify delay adapter, offline.

fixtures/apify/wien-muenchen-2026-12-17.json is a real actor result captured on 2026-12-18
(past day, so DB had no realtime data). The realtime item below is synthetic, to test the arithmetic.
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from adapters import apify_delay

ITEMS = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures" / "apify" / "wien-muenchen-2026-12-17.json").read_text(
        encoding="utf-8"
    )
)
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
TICKET = {
    "origin": "Wien Hbf",
    "destination": "München Hbf",
    "train_number": "ICE 262",
    "departure_at": "2026-12-17T08:28:00+01:00",
}


def test_real_past_result_says_no_live_data_and_invents_nothing():
    result = apify_delay.reading(ITEMS, TICKET, NOW)
    assert result["status"] == "no_realtime"
    assert "delay_minutes" not in result
    assert "ICE 262" in result["train"]


def test_match_by_departure_time_when_number_differs():
    ticket = dict(TICKET, train_number="RJ 999", departure_at="2026-12-17T07:59:00+01:00")
    assert apify_delay.pick(ITEMS, ticket)["train_number"] == "544"


def test_no_match_outside_the_window():
    ticket = dict(TICKET, train_number=None, departure_at="2026-12-17T11:00:00+01:00")
    assert apify_delay.reading(ITEMS, ticket, NOW)["status"] == "no_match"


def test_realtime_arrival_gives_a_live_delay():
    synthetic = [
        {
            "train_type": "ICE",
            "train_number": "262",
            "departure_time": "2026-12-17T08:28:00",
            "arrival_time": "2026-12-17T12:32:00",
            "arrival_time_realtime": "2026-12-17T13:46:00",
            "cancelled": False,
        }
    ]
    result = apify_delay.reading(synthetic, TICKET, NOW)
    assert result["status"] == "live"
    assert result["source"] == "live"
    assert result["delay_minutes"] == 74
    assert result["captured_at"] == NOW.isoformat()


def test_fetch_returns_still_checking_instead_of_blocking(monkeypatch):
    release = threading.Event()

    def slow_run(key):
        release.wait(5)
        return ITEMS

    monkeypatch.setattr(apify_delay, "_run", slow_run)
    monkeypatch.setattr(apify_delay, "_jobs", {})
    ticket = dict(TICKET, departure_at="2026-12-17T08:29:00+01:00")
    assert apify_delay.fetch(ticket, wait_seconds=0.05)["status"] == "checking"
    release.set()
    assert apify_delay.fetch(ticket, wait_seconds=5)["status"] == "no_realtime"
