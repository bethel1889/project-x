"""Project X worker. Percept-1 is the realtime model; tools stay in this process."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli
from livekit.plugins import mazed

from adapters import apify_delay
from adapters.grok_real import read_ticket_image
from adapters.registry import delay_provider, grok_mode
from cases import Book, apply_seed, choose_payout, choose_route, mode_reply, settle_shown_ticket
from events import make_event, publish
from instructions import GREETING, INSTRUCTIONS, KEYTERMS
from store import Store
from tools import make_tools
from watcher import Clock, Watcher

load_dotenv(".env.local")

log = logging.getLogger("projectx")

# A watched real train is re-checked through Apify at most this often (each run costs ~$0.10).
WATCH_REFRESH_SECONDS = 300

server = AgentServer()


async def _read_stream(reader) -> str:
    if hasattr(reader, "read_all"):
        return await reader.read_all()
    parts: list[str] = []
    async for chunk in reader:
        parts.append(chunk if isinstance(chunk, str) else chunk.decode("utf-8"))
    return "".join(parts)


async def _read_bytes(reader) -> bytes:
    chunks = bytearray()
    async for chunk in reader:
        chunks.extend(chunk)
    return bytes(chunks)


async def _announce(room, session: AgentSession, steps: list[tuple[str, dict]], preface: str) -> None:
    for name, payload in steps:
        kind = "decision" if name == "check_claim" else "tool"
        label = str(payload.get("label") or payload.get("rule_id") or name)
        sponsor = "Grok" if name == "read_ticket" and payload.get("reader") == "grok" else None
        await publish(
            room,
            make_event(type=kind, name=name, label=label, data=payload, sponsor=sponsor),
        )
        if name == "check_claim" and payload.get("amount_cents") is not None:
            await publish(room, make_event(type="money", name=name, label="Amount", data=payload))
    summary = steps[-1][1].get("summary", "") if steps else ""
    decided = any(name == "check_claim" for name, _ in steps)
    watching = bool(steps) and steps[-1][1].get("state") == "watching"
    if steps and not decided and not watching and steps[-1][1].get("ok"):
        if delay_provider() == "apify":
            summary = f"{summary} Shall I check the live delay with DB?"
        else:
            summary = f"{summary} How many minutes late did it arrive?"
    await session.generate_reply(
        instructions=f"{preface} Say this to the user, then stop. Do not call a tool: {summary}"
    )


@server.rtc_session(agent_name="project-x")
async def entrypoint(ctx: JobContext):
    book = Book()
    session = AgentSession(
        llm=mazed.realtime.RealtimeModel(voice="sophie", keyterms=KEYTERMS),
    )

    def on_control(reader, participant_identity: str) -> None:
        async def run() -> None:
            try:
                raw = await _read_stream(reader)
                message = json.loads(raw)
                action = message.get("action")
                if action == "inject":
                    minutes = int(message.get("minutes", 74))
                    log.info("demo inject %s min from %s", minutes, participant_identity)
                    await watcher.inject_delay(minutes)
                    return
                if action == "arrive":
                    log.info("demo skip to arrival from %s", participant_identity)
                    await watcher.skip_to_arrival()
                    return
                if "visible" in message:
                    await watcher.set_visible(bool(message["visible"]))
                    return
                if "alerts" in message:  # result of the browser permission prompt
                    await watcher.record_alert_answer(str(message["alerts"]), source="browser")
                    return
                if "mode" in message:
                    payload = mode_reply(str(message["mode"]))
                    await publish(ctx.room, make_event(type="tool", name="set_mode", label=f"Mode: {payload.get('mode')}", data=payload))
                    await say(payload["summary"])
                    return
                if "choice" in message:  # a button press: records the route, not claim consent
                    case = book.active
                    found = watcher.alternatives.get(case.ticket.ticket_id) if case else None
                    payload = choose_route(
                        book, str(message["choice"]), alternatives=found, transcript="",
                        confirmed=bool(message.get("confirmed")), now=watcher.clock.now(),
                    )
                    watcher.save()
                    await watcher.publish_watches()
                    await publish(ctx.room, make_event(type="decision", name="choose_option", label=f"Choice: {payload.get('choice', message['choice'])}", data=payload))
                    await say(payload["summary"])
                    return
                if "payout" in message:
                    payload = choose_payout(book, str(message["payout"]))
                    await publish(ctx.room, make_event(type="claim", name="choose_payout", label=f"Payout: {message['payout']}", data=payload))
                    await say(payload["summary"])
                    return
                seed = int(message["seed"])
                log.info("demo seed %s from %s", seed, participant_identity)
                steps = apply_seed(book, seed, now=datetime.now(timezone.utc))
                await _announce(
                    ctx.room,
                    session,
                    steps,
                    "The demo seed was just checked by the rules engine.",
                )
            except Exception:
                log.exception("control message failed")

        asyncio.create_task(run())

    def on_snapshot(reader, participant_identity: str) -> None:
        async def run() -> None:
            try:
                book.snapshot = await _read_bytes(reader)
                log.info("ticket photo %s bytes from %s", len(book.snapshot), participant_identity)
                if grok_mode() != "real":
                    await session.generate_reply(
                        instructions=(
                            "Say this to the user, then stop: "
                            "I cannot read a photo in this mode. Pick a demo seed on screen."
                        )
                    )
                    return
                fields = await asyncio.to_thread(read_ticket_image, book.snapshot)
                steps = settle_shown_ticket(
                    book, fields, now=datetime.now(timezone.utc), reader="grok"
                )
                if book.seed is None and book.active and delay_provider() == "apify":
                    apify_delay.start(book.active.fields)  # start early; get_delay picks it up
                await _announce(
                    ctx.room,
                    session,
                    steps,
                    "The ticket photo was read and the rules engine decided the claim.",
                )
            except Exception:
                log.exception("snapshot failed")
                summary = "I could not read that photo. Hold the ticket steady and snap it again."
                await publish(
                    ctx.room,
                    make_event(
                        type="tool",
                        name="read_ticket",
                        label="Ticket read failed",
                        data={"ok": False, "summary": summary},
                        sponsor="Grok",
                        status="failed",
                    ),
                )
                await session.generate_reply(
                    instructions=f"Say this to the user, then stop. Do not call a tool: {summary}"
                )

        asyncio.create_task(run())

    ctx.room.register_text_stream_handler("projectx.control", on_control)
    ctx.room.register_byte_stream_handler("projectx.snapshot", on_snapshot)

    async def say(text: str) -> None:
        await session.generate_reply(
            instructions=f"Say this to the user, then stop. Do not call a tool: {text}"
        )

    async def emit(event: dict) -> None:
        await publish(ctx.room, event)

    def live_delay(case) -> dict | None:
        # Real trains only: demo seeds are fixtures that are not in DB's timetable.
        if delay_provider() != "apify" or case.fields.get("seed") is not None:
            return None
        apify_delay.start(case.fields, max_age_seconds=WATCH_REFRESH_SECONDS)
        return apify_delay.fetch(case.fields, wait_seconds=0)

    watcher = Watcher(book, store=Store(), clock=Clock(), say=say, emit=emit, live_delay=live_delay)

    await ctx.connect()
    await session.start(
        agent=Agent(instructions=INSTRUCTIONS, tools=make_tools(book, watcher)),
        room=ctx.room,
    )
    await session.generate_reply(instructions=GREETING)
    resumed = await watcher.resume()
    if resumed:
        log.info("resumed %s watched trains", resumed)
    loop = asyncio.create_task(watcher.run())

    async def stop_watcher() -> None:
        loop.cancel()

    ctx.add_shutdown_callback(stop_watcher)


if __name__ == "__main__":
    cli.run_app(server)
