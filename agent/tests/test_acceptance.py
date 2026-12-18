"""Acceptance test from AGENTS.md, at tool level with mocks.

Ticket shown to the camera -> delay detected -> proactive spoken alert -> user approves by voice ->
actual arrival re-checked -> claim ready on screen, announced by voice.
"""

import asyncio
from datetime import datetime, timezone

from cases import Book, record_consent, settle_shown_ticket
from store import Store
from watcher import Clock, Watcher

# Seed 7 leaves Wien Hbf at 20:30 Vienna time on 18 Dec 2026.
NOW = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)


class FixedClock(Clock):
    def __init__(self, moment: datetime) -> None:
        super().__init__()
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    def jump_to(self, moment: datetime) -> None:
        if moment > self.moment:
            self.moment = moment


def make_watcher(book: Book, path) -> tuple[Watcher, list[str], list[dict]]:
    spoken: list[str] = []
    events: list[dict] = []

    async def say(text: str) -> None:
        spoken.append(text)

    async def emit(event: dict) -> None:
        events.append(event)

    watcher = Watcher(book, store=Store(path), clock=FixedClock(NOW), say=say, emit=emit)
    return watcher, spoken, events


# What Grok returns for the printed seed-7 ticket held up to the camera.
SHOWN = {
    "operator": "oebb",
    "origin": "Wien Hauptbahnhof",
    "destination": "München Hauptbahnhof",
    "categories": ["RJ"],
    "train_number": "RJ 63",
    "fare_cents": 5900,
    "departure_at": None,
    "scheduled_arrival_at": None,
}


def test_acceptance_watch_alert_yes_arrival_claim(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        steps = settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
        assert steps[-1][1]["state"] == "watching"
        watched = await watcher.watch(book.active)
        assert watched["ok"] is True

        await watcher.inject_delay(74)
        assert len(spoken) == 1
        assert "€14.75" in spoken[0]
        assert "AI assistant" in spoken[0]
        assert any(event["name"] == "heads_up" for event in events)
        assert book.active.ticket.state == "watching"

        consent = record_consent(book, granted=True, transcript="yes please", now=NOW)
        assert consent["ok"] is True
        assert consent["state"] == "watching"

        await watcher.skip_to_arrival()
        return book.active

    case = asyncio.run(run())
    assert any(event["label"] == "Arrival re-checked" for event in events)
    assert case.ticket.state == "ready"
    assert case.pack is not None
    assert case.pack["amount_cents"] == 1_475
    assert "oebb.at" in case.pack["link"]
    assert spoken[-1].startswith("Your train has arrived. €14.75 is ready on screen.")
    assert "sent" not in spoken[-1].lower()
    claims = [event for event in events if event["type"] == "claim"]
    assert claims and claims[-1]["data"]["state"] == "ready"


def test_no_spoken_alert_under_60_and_no_claim_on_time(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
        await watcher.watch(book.active)
        await watcher.inject_delay(50)
        assert spoken == []
        assert any(event["name"] == "heads_up" for event in events)
        await watcher.skip_to_arrival()

    asyncio.run(run())
    assert book.active.ticket.state == "on_time"
    assert all(event["type"] != "claim" for event in events)


def test_consent_before_alert_is_refused(tmp_path):
    book = Book()
    make_watcher(book, tmp_path / "store.json")
    settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
    refused = record_consent(book, granted=True, transcript="yes", now=NOW)
    assert refused["ok"] is False


def test_watch_and_consent_survive_a_restart(tmp_path):
    path = tmp_path / "store.json"
    first = Book()
    watcher, _, _ = make_watcher(first, path)

    async def before():
        settle_shown_ticket(first, dict(SHOWN), now=NOW, reader="grok")
        await watcher.watch(first.active)
        await watcher.inject_delay(74)
        record_consent(first, granted=True, transcript="yes please", now=NOW)
        watcher.save()

    asyncio.run(before())

    second = Book()
    restarted, spoken, _ = make_watcher(second, path)

    async def after():
        assert await restarted.resume() == 1
        await restarted.tick()
        assert spoken == []  # the alert was already spoken before the restart
        await restarted.skip_to_arrival()

    asyncio.run(after())
    assert second.active.ticket.state == "ready"
    assert spoken[-1].startswith("Your train has arrived. €14.75")
