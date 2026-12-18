"""Acceptance tests from AGENTS.md at tool level, with mocks (no Apify, no LiveKit).

Track -> alert consent -> inject delay -> provisional claim + alternatives in parallel -> alert (visible)
-> choice "stay on" -> arrival re-check -> claim ready -> payout voucher (ÖBB).
"""

import asyncio
from datetime import datetime, timezone

import pytest

from cases import Book, choose_payout, choose_route, mode_reply, record_consent, settle_shown_ticket
from store import Store
from watcher import ALERT_QUESTION, Clock, Watcher

# Seed 7 (RJX 166) leaves Wien Hbf at 18:30 Vienna time on 18 Dec 2026.
NOW = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_apify(monkeypatch):
    monkeypatch.setenv("DELAY_PROVIDER", "replay")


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
    "categories": ["RJX"],
    "train_number": "RJX 166",
    "fare_cents": 5900,
    "departure_at": None,
    "scheduled_arrival_at": None,
}


async def track_and_delay(book: Book, watcher: Watcher, minutes: int = 74) -> None:
    steps = settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
    assert steps[-1][1]["state"] == "watching"
    watched = await watcher.watch(book.active)
    assert ALERT_QUESTION in watched["summary"]
    await watcher.record_alert_answer("granted", source="browser")
    await watcher.inject_delay(minutes)
    await watcher.settle()


def names(events: list[dict]) -> list[str]:
    return [event["name"] for event in events]


def test_modes_are_offered_and_understood():
    assert mode_reply("claims")["mode"] == "claims"
    assert mode_reply("track my trip")["mode"] == "track"
    assert mode_reply("")["ok"] is False


def test_acceptance_track_alert_stay_arrival_claim_voucher(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        await track_and_delay(book, watcher)
        # Provisional claim and alternatives each published their own steps.
        assert "provisional_claim" in names(events) and "find_alternatives" in names(events)
        provisional = [e for e in events if e["name"] == "provisional_claim" and e["type"] == "decision"][0]
        assert provisional["label"] == "Provisional – final after arrival"
        assert provisional["data"]["amount_cents"] == 1_475
        found = [e for e in events if e["name"] == "find_alternatives" and e["status"] == "done"][0]["data"]
        assert found["status"] == "sample" and found["source_label"].startswith("Sample data, captured")
        assert len(found["options"]) <= 2 and found["stay_on"]["label"].startswith("Stay on")
        # Visible page: the alert is spoken right away, after one "calling" pulse.
        assert "calling" in names(events)
        assert len(spoken) == 1 and "AI assistant" in spoken[0] and "€14.75" in spoken[0]
        assert "switch, stay on and claim, or get a refund" in spoken[0]
        assert book.active.ticket.state == "watching"  # not ready before arrival

        stay = choose_route(book, "stay", alternatives=found, transcript="stay on and claim", confirmed=False, now=NOW)
        assert stay["ok"] is True
        await watcher.skip_to_arrival()

    asyncio.run(run())
    case = book.active
    assert any(event["label"] == "Arrival re-checked" for event in events)
    assert case.ticket.state == "ready" and case.pack["amount_cents"] == 1_475
    assert spoken[-1].startswith("Your train has arrived. €14.75 is ready on screen.")
    assert spoken[-1].endswith("Paid to your bank, or as a voucher for your next ticket?")
    assert "Payout: Paid to the payment method used for the ticket (ÖBB default)." in case.pack["copy"]

    voucher = choose_payout(book, "voucher")
    assert voucher["ok"] is True
    assert "Request payout as ÖBB voucher" in case.pack["copy"]
    assert "10 years" in case.pack["payout_line"]
    assert "oebb.at" in case.pack["payout_source"]
    consents = Store(tmp_path / "store.json").records("alert_consents")
    assert consents and consents[0]["answer"] == "granted"


def test_refund_means_no_compensation(tmp_path):
    book = Book()
    watcher, spoken, _ = make_watcher(book, tmp_path / "store.json")

    async def run():
        await track_and_delay(book, watcher)
        found = watcher.alternatives[book.active.ticket.ticket_id]
        ask = choose_route(book, "refund", alternatives=found, transcript="refund", confirmed=False, now=NOW)
        assert ask["needs_confirmation"] is True
        assert ask["summary"].startswith("A refunded trip gets no delay compensation.")
        assert book.active.ticket.state == "watching"
        done = choose_route(book, "refund", alternatives=found, transcript="yes, refund", confirmed=True, now=NOW)
        assert done["amount_cents"] == 0 and done["rule_id"] == "EU-2021-782-REFUND"
        await watcher.tick()

    asyncio.run(run())
    assert book.active.ticket.state == "refunded"
    assert all(watch["done"] for watch in watcher.watches.values())


def test_switch_to_faster_train_owes_nothing(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        await track_and_delay(book, watcher)
        found = watcher.alternatives[book.active.ticket.ticket_id]
        assert found["options"][0]["train"] == "ICE"  # earliest arrival first
        plan = choose_route(book, "switch", alternatives=found, transcript="switch", confirmed=False, now=NOW)
        assert "Nothing is booked" in plan["summary"]
        assert "Likely covered" in plan["summary"]
        await watcher.skip_to_arrival()

    asyncio.run(run())
    assert book.active.ticket.state == "on_time"
    assert book.active.pack is None
    assert "nothing is owed" in spoken[-1]
    assert all(event["type"] != "claim" for event in events)


def test_db_voucher_is_offered_with_its_limits(tmp_path):
    from cases import apply_seed, prepare_claim

    book = Book()
    apply_seed(book, 2, now=NOW)  # DB ICE, +130 min
    record_consent(book, granted=True, transcript="yes", now=NOW)
    ready = prepare_claim(book, now=NOW)
    assert "Bank transfer" in ready["pack"]["payout_line"]
    voucher = choose_payout(book, "voucher")
    assert "DB voucher" in voucher["pack"]["payout_line"]
    assert "does not say how long" in voucher["summary"]
    assert "bahn.de" in voucher["pack"]["payout_source"]


def test_hidden_page_notifies_and_waits_until_visible(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        await watcher.set_visible(False)
        await track_and_delay(book, watcher)
        alert = [e for e in events if e["name"] == "rescue_alert"][0]
        assert alert["data"]["notify"] is True
        assert alert["data"]["title"] == "Project X: your train is delayed"
        assert "Tap to talk." in alert["data"]["body"]
        assert spoken == []  # nobody there to hear it
        await watcher.set_visible(True)
        assert len(spoken) == 1 and "€14.75" in spoken[0]
        await watcher.set_visible(False)
        await watcher.set_visible(True)
        assert len(spoken) == 1  # never repeated

    asyncio.run(run())


def test_declined_permission_keeps_in_app_alert_only(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        await watcher.record_alert_answer("denied", source="browser")
        await watcher.record_alert_answer("denied", source="browser")
        assert spoken == ["Browser alerts are off here, so I'll alert you inside the app only."]
        settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
        watched = await watcher.watch(book.active)
        assert ALERT_QUESTION not in watched["summary"]  # not asked again
        await watcher.inject_delay(74)
        await watcher.settle()

    asyncio.run(run())
    alert = [e for e in events if e["name"] == "rescue_alert"][0]
    assert alert["data"]["notify"] is False
    assert len(spoken) == 2 and "€14.75" in spoken[1]


def test_no_spoken_alert_under_60_and_no_claim_on_time(tmp_path):
    book = Book()
    watcher, spoken, events = make_watcher(book, tmp_path / "store.json")

    async def run():
        settle_shown_ticket(book, dict(SHOWN), now=NOW, reader="grok")
        await watcher.watch(book.active)
        await watcher.inject_delay(50)
        await watcher.settle()
        assert spoken == []
        assert "heads_up" in names(events)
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
        await track_and_delay(first, watcher)
        record_consent(first, granted=True, transcript="yes please", now=NOW)
        watcher.save()

    asyncio.run(before())

    second = Book()
    restarted, spoken, _ = make_watcher(second, path)

    async def after():
        assert await restarted.resume() == 1
        await restarted.tick()
        assert spoken == []  # the alert was already given before the restart
        await restarted.skip_to_arrival()

    asyncio.run(after())
    assert second.active.ticket.state == "ready"
    assert spoken[-1].startswith("Your train has arrived. €14.75")
