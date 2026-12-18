"""Project X worker. Percept-1 is the realtime model; tools stay in this process."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli
from livekit.plugins import mazed

from cases import Book, apply_seed
from events import make_event, publish
from instructions import GREETING, INSTRUCTIONS, KEYTERMS
from tools import make_tools

load_dotenv(".env.local")

log = logging.getLogger("projectx")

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
                seed = int(message["seed"])
                log.info("demo seed %s from %s", seed, participant_identity)
                steps = apply_seed(book, seed, now=datetime.now(timezone.utc))
                for name, payload in steps:
                    kind = "decision" if name == "check_claim" else "tool"
                    label = str(payload.get("label") or payload.get("rule_id") or name)
                    await publish(
                        ctx.room,
                        make_event(type=kind, name=name, label=label, data=payload),
                    )
                    if name == "check_claim":
                        await publish(
                            ctx.room,
                            make_event(type="money", name=name, label="Amount", data=payload),
                        )
                summary = steps[-1][1].get("summary", "")
                await session.generate_reply(
                    instructions=(
                        "The demo seed was just checked by the rules engine. "
                        f"Say this to the user, then stop. Do not call a tool: {summary}"
                    )
                )
            except Exception:
                log.exception("control message failed")

        asyncio.create_task(run())

    def on_snapshot(reader, participant_identity: str) -> None:
        async def run() -> None:
            try:
                book.snapshot = await _read_bytes(reader)
                log.info("ticket photo %s bytes from %s", len(book.snapshot), participant_identity)
                await session.generate_reply(
                    instructions=(
                        "A ticket photo just arrived. Call read_ticket now. "
                        "Do not invent fields."
                    )
                )
            except Exception:
                log.exception("snapshot failed")

        asyncio.create_task(run())

    ctx.room.register_text_stream_handler("projectx.control", on_control)
    ctx.room.register_byte_stream_handler("projectx.snapshot", on_snapshot)

    await ctx.connect()
    await session.start(
        agent=Agent(instructions=INSTRUCTIONS, tools=make_tools(book)),
        room=ctx.room,
    )
    await session.generate_reply(instructions=GREETING)


if __name__ == "__main__":
    cli.run_app(server)
