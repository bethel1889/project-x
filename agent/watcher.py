"""Background watch on future trains. Speaks up on its own when a watched train becomes claimable.

The clock is injectable so the demo can jump to arrival and tests run without waiting.
Amounts come from the rules engine (via cases); this module only decides when to speak.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from adapters.registry import load_delay
from cases import (
    Book,
    Case,
    apply_seed,
    assess,
    attach_cause,
    euros,
    expected_decision,
    open_ticket,
    prepare_claim,
    seed_cause,
    vienna_label,
)
from domain.consent import Consent
from domain.journey import Journey
from events import make_event
from store import Store

log = logging.getLogger("projectx.watcher")

HEADS_UP_MINUTES = 45
ALERT_MINUTES = 60
DEMO_SEED = 7

Say = Callable[[str], Awaitable[None]]
Emit = Callable[[dict], Awaitable[None]]


class Clock:
    """Real UTC time plus a demo offset that only moves forward."""

    def __init__(self) -> None:
        self.offset = timedelta(0)

    def now(self) -> datetime:
        return datetime.now(timezone.utc) + self.offset

    def jump_to(self, moment: datetime) -> None:
        if moment > self.now():
            self.offset = moment - datetime.now(timezone.utc)


class Watcher:
    def __init__(
        self,
        book: Book,
        *,
        store: Store,
        clock: Clock,
        say: Say,
        emit: Emit,
        read_delay: Callable[[Case], dict] | None = None,
        live_delay: Callable[[Case], dict | None] | None = None,
        poll_seconds: float = 2.0,
    ) -> None:
        self.live_delay = live_delay
        self.book = book
        self.store = store
        self.clock = clock
        self.say = say
        self.emit = emit
        self.read_delay = read_delay or self._replay_delay
        self.poll_seconds = poll_seconds
        self.watches: dict[str, dict] = {}
        self._lock = asyncio.Lock()

    # ---- delay source -------------------------------------------------
    def _replay_delay(self, case: Case) -> dict:
        """Latest reading for a watched train: an injected demo reading, else the seed replay."""
        if case.delay is not None:
            return dict(case.delay)
        seed = case.fields.get("seed")
        if seed is not None:
            return load_delay(int(seed))
        return {"delay_minutes": 0, "source": "stale", "captured_at": self.clock.now().isoformat()}

    # ---- persistence --------------------------------------------------
    def _record(self, case: Case) -> dict:
        watch = self.watches[case.ticket.ticket_id]
        consent = None
        if case.consent is not None and case.consent.granted:
            consent = {
                "transcript": case.consent.transcript,
                "consented_at": case.consent.consented_at.isoformat(),
            }
        return {
            "ticket_id": case.ticket.ticket_id,
            "fields": case.fields,
            "delay": case.delay,
            "heads_up": watch.get("heads_up", False),
            "alerted": watch.get("alerted", False),
            "done": watch.get("done", False),
            "consent": consent,
        }

    def save(self) -> None:
        records = [
            self._record(self.book.cases[ticket_id])
            for ticket_id in self.watches
            if ticket_id in self.book.cases
        ]
        self.store.save_watches(records)

    async def resume(self) -> int:
        """Rebuild watches saved by an earlier session. Returns how many resumed."""
        resumed = 0
        for record in self.store.load_watches():
            if record.get("done"):
                continue
            fields = record["fields"]
            case_id = record["ticket_id"]
            previous = self.book.active_id
            open_ticket(self.book, fields, now=self.clock.now(), reader="store")
            case = self.book.cases[case_id]
            try:
                case.journey = Journey(
                    operator=fields["operator"],
                    origin=fields["origin"],
                    destination=fields["destination"],
                    categories=tuple(fields.get("categories") or ()),
                    departure_at=datetime.fromisoformat(fields["departure_at"]),
                    scheduled_arrival_at=datetime.fromisoformat(fields["scheduled_arrival_at"]),
                )
            except (KeyError, ValueError):
                log.warning("skipping unreadable watch %s", case_id)
                del self.book.cases[case_id]
                self.book.active_id = previous
                continue
            case.ticket.watch()
            case.delay = record.get("delay")
            if record.get("consent"):
                case.consent = Consent(
                    ticket_id=case_id,
                    transcript=record["consent"]["transcript"],
                    consented_at=datetime.fromisoformat(record["consent"]["consented_at"]),
                    granted=True,
                )
            self.watches[case_id] = {
                "heads_up": record.get("heads_up", False),
                "alerted": record.get("alerted", False),
                "done": False,
            }
            self.book.active_id = previous or case_id
            resumed += 1
        if resumed:
            await self.publish_watches()
        return resumed

    # ---- actions ------------------------------------------------------
    async def watch(self, case: Case) -> dict:
        if case.ticket.state != "watching" or case.journey is None:
            return {"ok": False, "summary": "Only a train that has not left yet can be watched."}
        existing = self.watches.get(case.ticket.ticket_id)
        if existing is None or existing.get("done"):
            self.watches[case.ticket.ticket_id] = {"heads_up": False, "alerted": False, "done": False}
        self.save()
        await self.publish_watches()
        when = vienna_label(case.journey.departure_at)
        return {
            "ok": True,
            "state": "watching",
            "ticket_id": case.ticket.ticket_id,
            "summary": (
                f"I am watching the {when} train to {case.journey.destination}. "
                "I will speak up if it runs late."
            ),
        }

    def _target(self) -> Case | None:
        for ticket_id, watch in self.watches.items():
            if not watch.get("done") and ticket_id in self.book.cases:
                return self.book.cases[ticket_id]
        return None

    async def inject_delay(self, minutes: int) -> dict:
        """Demo control: put an expected delay on the watched train (watching seed 7 if none)."""
        async with self._lock:
            case = self._target()
            if case is None:
                active = self.book.active
                if active is None or active.ticket.state != "watching":
                    apply_seed(self.book, DEMO_SEED, now=self.clock.now())
                    active = self.book.active
                if active is None:
                    return {"ok": False, "summary": "There is no future train to watch."}
                await self.watch(active)
                case = active
            now = self.clock.now()
            case.delay = {
                "delay_minutes": int(minutes),
                "source": "replayed",
                "captured_at": now.isoformat(),
                "label": f"Demo data, captured {vienna_label(now)}",
                "injected": True,
                "demo": True,
            }
            self.save()
            await self.emit(
                make_event(
                    type="tool",
                    name="get_delay",
                    label=case.delay["label"],
                    data={"summary": f"Expected delay set to {minutes} minutes for the demo.", **case.delay},
                )
            )
        await self.tick()
        return {"ok": True, "summary": f"Injected {minutes} minutes."}

    async def skip_to_arrival(self) -> dict:
        """Demo control: move the clock just past the expected arrival of the watched train."""
        case = self._target()
        if case is None or case.journey is None:
            return {"ok": False, "summary": "No watched train to arrive."}
        minutes = int((case.delay or {}).get("delay_minutes") or 0)
        self.clock.jump_to(case.journey.scheduled_arrival_at + timedelta(minutes=minutes + 1))
        await self.tick()
        return {"ok": True, "summary": "Clock moved past arrival."}

    # ---- the loop -----------------------------------------------------
    async def tick(self) -> None:
        async with self._lock:
            now = self.clock.now()
            for ticket_id, watch in list(self.watches.items()):
                case = self.book.cases.get(ticket_id)
                if watch.get("done") or case is None or case.journey is None:
                    continue
                await self._refresh_live(case)
                minutes = int((case.delay or {}).get("delay_minutes") or 0)
                arrival = case.journey.scheduled_arrival_at + timedelta(minutes=minutes)
                if now >= arrival:
                    await self._arrive(case, watch, now)
                else:
                    await self._check_expected(case, watch, minutes, now)

    async def _refresh_live(self, case: Case) -> None:
        """Take a newer live reading for a real watched train. Demo injections are left alone."""
        if self.live_delay is None or (case.delay or {}).get("injected"):
            return
        try:
            live = self.live_delay(case)
        except Exception:
            log.exception("live delay refresh failed")
            return
        if not live or live.get("status") != "live":
            return
        previous = (case.delay or {}).get("delay_minutes")
        case.delay = {
            "delay_minutes": live["delay_minutes"],
            "source": "live",
            "captured_at": live["captured_at"],
            "label": f"Live from DB via Apify, captured {vienna_label(datetime.fromisoformat(live['captured_at']))}",
        }
        if previous != live["delay_minutes"]:
            self.save()
            await self.emit(
                make_event(
                    type="tool",
                    name="get_delay",
                    label=case.delay["label"],
                    sponsor="Apify",
                    data={"summary": f"{live['train']} expected {live['delay_minutes']} minutes late.", **case.delay},
                )
            )
            await self.publish_watches()

    async def _check_expected(self, case: Case, watch: dict, minutes: int, now: datetime) -> None:
        preview = expected_decision(case, now=now)
        if preview is None or preview.amount_cents <= 0:
            return
        amount = euros(preview.amount_cents)
        changed = False
        if minutes >= HEADS_UP_MINUTES and not watch.get("heads_up"):
            watch["heads_up"] = True
            changed = True
            await self.emit(
                make_event(
                    type="alert",
                    name="heads_up",
                    label=f"Heads-up: likely owed about {amount}",
                    data={"summary": preview.reason, "amount_cents": preview.amount_cents},
                )
            )
        if minutes >= ALERT_MINUTES and not watch.get("alerted"):
            watch["alerted"] = True
            changed = True
            self.book.active_id = case.ticket.ticket_id
            payload = {
                "amount_cents": preview.amount_cents,
                "rule_id": preview.rule_id,
                "reason": preview.reason,
                "source_url": preview.source_url,
                "state": "watching",
                "summary": preview.reason,
            }
            await self.emit(make_event(type="alert", name="watch_alert", label="Expected delay over 60 minutes", data=payload))
            await self.emit(make_event(type="money", name="watch_alert", label="Likely", data=payload))
            train = case.fields.get("train_number") or "watched train"
            await self.say(
                f"Project X, your AI assistant, here: about {amount} is likely owed. "
                f"Your {train} to {case.journey.destination} is expected {minutes} minutes late. "
                "Shall I prepare the claim when you arrive?"
            )
        if changed:
            self.save()
            await self.publish_watches()

    async def _arrive(self, case: Case, watch: dict, now: datetime) -> None:
        """Re-check the ACTUAL arrival delay, then let the rules engine decide."""
        actual = self.read_delay(case)
        actual = {**actual, "captured_at": actual.get("captured_at") or now.isoformat()}
        case.delay = actual
        label = actual.get("label") or f"Arrival re-checked, captured {vienna_label(now)}"
        await self.emit(
            make_event(
                type="tool",
                name="get_delay",
                label="Arrival re-checked",
                data={
                    "summary": f"Actual arrival delay: {actual['delay_minutes']} minutes. {label}.",
                    **actual,
                },
            )
        )
        self.book.active_id = case.ticket.ticket_id
        case.ticket.arrive()
        seed = case.fields.get("seed")
        if seed is not None:
            caused = attach_cause(self.book, seed_cause(int(seed)))
            await self.emit(make_event(type="tool", name="get_delay_cause", label=caused["summary"], data=caused))
        decision = assess(self.book, now=now)
        await self.emit(make_event(type="decision", name="check_claim", label=decision.get("rule_id") or "Rules engine", data=decision))
        if decision.get("amount_cents") is not None:
            await self.emit(make_event(type="money", name="check_claim", label="Amount", data=decision))
        watch["done"] = True
        spoken = decision.get("summary", "")
        if decision.get("state") == "claimable" and case.consent is not None:
            ready = prepare_claim(self.book, now=now)
            await self.emit(make_event(type="claim", name="prepare_claim", label="Claim pack", data=ready))
            spoken = f"Your train has arrived. {ready['summary']}"
        elif decision.get("state") == "claimable":
            spoken = f"Your train has arrived. {spoken}"
        self.save()
        await self.publish_watches()
        await self.say(spoken)

    async def publish_watches(self) -> None:
        rows = []
        for ticket_id, watch in self.watches.items():
            case = self.book.cases.get(ticket_id)
            if case is None or case.journey is None:
                continue
            rows.append(
                {
                    "ticket_id": ticket_id,
                    "train": case.fields.get("train_number"),
                    "route": f"{case.journey.origin} → {case.journey.destination}",
                    "departure": vienna_label(case.journey.departure_at),
                    "expected_delay_minutes": int((case.delay or {}).get("delay_minutes") or 0),
                    "state": case.ticket.state,
                    "consent": case.consent is not None,
                    "done": bool(watch.get("done")),
                }
            )
        await self.emit(make_event(type="alert", name="watches", label="Watched trips", data={"watches": rows}))

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("watch tick failed")
            await asyncio.sleep(self.poll_seconds)
