"""Project X worker. Percept-1 is the realtime model; tools stay in this process."""

import logging

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, function_tool
from livekit.plugins import mazed

from hello import connection_status_json
from instructions import GREETING, INSTRUCTIONS, KEYTERMS

load_dotenv(".env.local")

log = logging.getLogger("projectx")

server = AgentServer()


@function_tool
async def ping_project_x() -> str:
    """Confirm the voice connection.

    Call this when the user says hello or asks whether you can hear them.
    Read the summary back in one short sentence.
    """
    log.info("ping_project_x")
    return connection_status_json()


@server.rtc_session(agent_name="project-x")
async def entrypoint(ctx: JobContext):
    await ctx.connect()
    session = AgentSession(
        llm=mazed.realtime.RealtimeModel(voice="sophie", keyterms=KEYTERMS),
    )
    await session.start(
        agent=Agent(instructions=INSTRUCTIONS, tools=[ping_project_x]),
        room=ctx.room,
    )
    await session.generate_reply(instructions=GREETING)


if __name__ == "__main__":
    cli.run_app(server)
