"""Thin tools. Percept-1 only speaks the summary these return."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from livekit.agents import RunContext, function_tool, get_job_context

from adapters import apify_delay
from adapters.grok_real import read_ticket_image
from adapters.registry import delay_provider, grok_mode

# Percept-1 tool timeout is 55 s; leave room for the reply.
APIFY_WAIT_SECONDS = 40
from cases import (
    Book,
    assess,
    attach_cause,
    attach_delay,
    identify_journey as name_journey,
    list_money as total_money,
    open_ticket,
    prepare_claim as build_claim,
    record_consent as store_consent,
    record_stated_delay,
    remember_seed,
    seed_cause,
    seed_delay,
    seed_fields,
)
from events import make_event, publish

log = logging.getLogger("projectx.tools")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _public(payload: dict) -> str:
    keep = ("ok", "summary", "amount_cents", "eligible", "state", "rule_id", "source")
    return json.dumps({key: payload[key] for key in keep if key in payload})


async def _emit(
    name: str,
    label: str,
    payload: dict,
    *,
    sponsor: str | None = None,
    kind: str = "tool",
    status: str = "done",
) -> None:
    event = make_event(
        type=kind, name=name, label=label, data=payload, sponsor=sponsor, status=status
    )
    job = get_job_context()
    await publish(job.room, event)


def make_tools(book: Book, watcher=None):
    @function_tool
    async def read_ticket(context: RunContext) -> str:
        """Read the latest ticket photo or the selected demo seed.

        Call this when the user holds up a ticket, snaps one, or a demo seed is chosen.
        Ask them to confirm the fields. Read back only the summary.
        """
        del context
        if book.active and book.active.decision is not None:
            payload = assess(book, now=_now())
            await _emit("check_claim", payload.get("rule_id") or "Rules engine", payload, kind="decision")
            return _public(payload)
        mode = grok_mode()
        reader = "seed"
        sponsor = None
        note = ""
        try:
            if mode == "real" and book.snapshot:
                fields = read_ticket_image(book.snapshot)
                reader = "grok"
                sponsor = "Grok"
            elif book.seed is not None:
                fields = seed_fields(book.seed)
                if mode == "real":
                    note = "No photo arrived, so this is the selected demo seed. "
            else:
                payload = {
                    "ok": False,
                    "summary": "I need a ticket photo, or a demo seed from the screen.",
                }
                await _emit("read_ticket", "No ticket yet", payload, status="failed")
                return _public(payload)
        except Exception as exc:
            log.warning("read_ticket failed: %s", exc)
            if book.seed is None:
                payload = {"ok": False, "summary": f"I could not read that photo. {exc}"}
                await _emit("read_ticket", "Ticket read failed", payload, sponsor="Grok", status="failed")
                return _public(payload)
            fields = seed_fields(book.seed)
            note = f"The photo read failed, so this is demo seed {book.seed}. "
        fields = remember_seed(book, fields)
        payload = open_ticket(book, fields, now=_now(), reader=reader)
        payload["summary"] = note + payload["summary"]
        label = "powered by Grok" if sponsor else f"Demo seed {fields.get('seed', '')}".strip()
        await _emit("read_ticket", label, payload, sponsor=sponsor)
        return _public(payload)

    @function_tool
    async def identify_journey(context: RunContext) -> str:
        """Confirm the ticket the user just accepted and name the journey.

        Call this only after the user confirms the fields from read_ticket.
        """
        del context
        payload = name_journey(book, now=_now())
        case = book.active
        if payload.get("ok") and book.seed is None and case is not None and delay_provider() == "apify":
            apify_delay.start(case.fields)  # start early; get_delay picks it up
        await _emit("identify_journey", "Journey", payload)
        return _public(payload)

    @function_tool
    async def get_delay(context: RunContext, delay_minutes: int | None = None) -> str:
        """Look up the arrival delay for the confirmed ticket.

        Say the summary, including whether the figure is live, a replay, or from the user.
        Pass delay_minutes only when the user states how many minutes late the train arrived.
        When this returns ok, call get_delay_cause and then check_claim.

        Args:
            delay_minutes: arrival delay in minutes, only if the user just said it.
        """
        del context
        sponsor = None
        case = book.active
        if delay_minutes is not None:
            payload = record_stated_delay(book, delay_minutes, now=_now())
        elif book.seed is not None:
            # Demo seeds are fixtures, not trains in DB's timetable: they keep their labelled replay.
            payload = attach_delay(book, seed_delay(book.seed))
        elif delay_provider() == "apify" and case is not None and case.journey is not None:
            sponsor = "Apify"
            await _emit("get_delay", "Checking live delay", {"summary": "Asking DB through Apify."}, sponsor=sponsor, status="running")
            live = await asyncio.to_thread(apify_delay.fetch, case.fields, wait_seconds=APIFY_WAIT_SECONDS)
            if live["status"] == "live":
                payload = attach_delay(book, live)
                payload["summary"] = f"{payload['summary']} DB lists it as {live['train']}."
            elif live["status"] == "checking":
                payload = {"ok": False, "summary": "Still checking the live delay with Apify. Ask me again in a moment."}
            else:
                payload = {
                    "ok": False,
                    "summary": f"{live['summary']} How many minutes late did it arrive?",
                }
        else:
            payload = {
                "ok": False,
                "summary": "I have no recorded delay for this ticket. How many minutes late did it arrive?",
            }
        label = payload.get("label") or ("powered by Apify" if sponsor else "Delay")
        await _emit("get_delay", label, payload, sponsor=sponsor, status="done" if payload.get("ok") else "failed")
        return _public(payload)

    @function_tool
    async def get_delay_cause(context: RunContext) -> str:
        """Fetch the disruption notice and classify the cause.

        Call this after get_delay and before check_claim.
        """
        del context
        if book.seed is not None:
            payload = attach_cause(book, seed_cause(book.seed))
        elif book.active and book.active.delay is not None:
            payload = attach_cause(
                book,
                {
                    "cause": None,
                    "source": "none",
                    "summary": "No disruption notice is on file.",
                },
            )
        else:
            payload = {"ok": False, "summary": "I need the delay before the disruption notice."}
        await _emit("get_delay_cause", payload.get("summary", "Cause"), payload)
        return _public(payload)

    @function_tool
    async def check_claim(context: RunContext) -> str:
        """Ask the rules engine if compensation is owed, and how many cents.

        Never calculate the amount yourself. Say the summary, euro amount first when one is owed.
        """
        del context
        payload = assess(book, now=_now())
        await _emit("check_claim", payload.get("rule_id") or "Rules engine", payload, kind="decision")
        if payload.get("amount_cents") is not None:
            await _emit(
                "check_claim",
                "Amount",
                payload,
                kind="money",
            )
        return _public(payload)

    @function_tool
    async def record_consent(context: RunContext, granted: bool, transcript: str) -> str:
        """Store a spoken yes or no for preparing the claim.

        Args:
            granted: true only when the user clearly agrees.
            transcript: the user's words, kept with the consent record.
        """
        del context
        now = watcher.clock.now() if watcher is not None else _now()
        payload = store_consent(book, granted=granted, transcript=transcript, now=now)
        if watcher is not None and payload.get("state") == "watching":
            watcher.save()
            await watcher.publish_watches()
        await _emit("record_consent", "Consent", payload)
        return _public(payload)

    @function_tool
    async def watch_train(context: RunContext) -> str:
        """Watch the confirmed train that has not left yet, and speak up if it runs late.

        Call this when the user agrees to have the train watched, after identify_journey
        says it has not left. Read back only the summary.
        """
        del context
        if watcher is None or book.active is None:
            payload = {"ok": False, "summary": "I need a confirmed future train before I can watch it."}
        else:
            payload = await watcher.watch(book.active)
        await _emit("watch_train", "Watching", payload)
        return _public(payload)

    @function_tool
    async def prepare_claim(context: RunContext) -> str:
        """Build the on-screen claim pack. Refuses without a spoken yes.

        Tell the user the amount is on screen and that they send it themselves.
        Do not say it was sent. Do not read out names, addresses or payment details.
        """
        del context
        payload = build_claim(book, now=_now())
        await _emit("prepare_claim", "Claim pack", payload, kind="claim")
        spoken = {key: payload[key] for key in ("ok", "summary", "state") if key in payload}
        return json.dumps(spoken)

    @function_tool
    async def list_money(context: RunContext) -> str:
        """Total the amounts the rules engine has already decided in this call."""
        del context
        payload = total_money(book)
        await _emit("list_money", "Money", payload, kind="money")
        return _public(payload)

    return [
        read_ticket,
        identify_journey,
        get_delay,
        get_delay_cause,
        check_claim,
        record_consent,
        prepare_claim,
        list_money,
        watch_train,
    ]
