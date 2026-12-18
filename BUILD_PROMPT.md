# Build prompt (one-time task; project context is in AGENTS.md)

<role>
You are my lead engineer for a one-day hackathon build (12:00–18:00). Work fast, decide yourself, keep the code simple
and demo-ready. Challenge anything unrealistic.
</role>

<goal>
Build Project X as described in AGENTS.md: a Python LiveKit agent running Mazed Percept-1, with tools backed by a
deterministic rules engine, plus the LiveKit React starter as the front end. Grok, Apify and Olostep sit behind
adapters with working mocks, switched on by env variables.
</goal>

<step_0>
Start in plan mode.
- Read AGENTS.md, UNVIBE.md and the Mazed docs at https://percept.mazed.ai. Do not overwrite or restructure AGENTS.md;
  only update "Commands" and "Status".
- If the folder already has code from earlier (TypeScript/Next.js app, CLAUDE.md, "Adonai"): list what is reusable
  (rules data, fixtures, UI ideas), port the rules engine to Python, and don't keep a second backend.
- Spot-check the rule sources; report contradictions instead of changing rules.
- Show a plan of max 25 lines (milestones, folder layout, the UNVIBE quality line, fonts, colour tokens) and wait for approval.
- Ask at most 3 questions, only if essential. Check that LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET and
  MAZED_API_KEY are in agent/.env.local; if not, tell me to add them (never ask me to paste keys into chat).
</step_0>

<milestones>
After each: run tests and the app, fix issues, update "Status" in AGENTS.md, commit, give me a 3-line summary, continue.
Target clock times (Vienna) in brackets; if a milestone runs 20+ min late, cut scope inside it, not later milestones' core.
0. [→13:20] Mazed hello-world (max 40 min): agent.py with RealtimeModel + one dummy tool, web starter connected to LiveKit Cloud,
   I can talk to it in the browser with my camera on and it calls the tool. If this fails, stop and tell me why.
1. [→13:50] Engine + domain in Python: rules JSON, compensation, deadlines, state machine, consent; pytest incl. 59/60/119/120 min,
   exactly €4, blank price, refunded trip, force majeure vs strike, regional ÖBB.
2. [→14:50] Reporting by voice: tools read_ticket (Snap ticket → Grok fake/real), identify_journey, get_delay (replay),
   get_delay_cause (mock), check_claim, record_consent, prepare_claim; instructions for short spoken answers;
   events published to the web panels (agent log with sponsor labels, money card, claim pack).
3. [→15:40] Tracking: watch_train + watcher task + demo controls (inject delay, simulate time) → Project X speaks up unprompted
   via generate_reply → spoken yes → actual arrival re-check → claim ready. Watches persist across restarts.
   Acceptance test from AGENTS.md as a pytest (scripted tool sequence + mocks).
4. [→16:40] Real adapters, each only after reading its docs: Grok vision read_ticket → Apify DelaySource (start runs early,
   cache, never block past 55 s) → Olostep cause + Grok classification → Apify RulesWatch. If one takes more than
   ~40 min, keep its mock, note it in Status, move on.
5. [16:45 freeze →17:15] UI polish: UNVIBE audit + finish checklist (time-box ~40 min), failure states (spoken short, on screen full),
   source + captured_at labels, header line "Other travel apps tell you what went wrong. We make it right."
6. [→17:30] seed_sync, README (setup incl. LiveKit Cloud, env vars, demo script, real vs mocked table), PLUGIN.md (per adapter:
   interface, mock, env switch, types, contract test, where it shows in the UI, status).
</milestones>

<demo_script>
0:00 Hook: "Raise your hand if a train made you late this year. You were probably owed money and never claimed it."
0:30 Live call already open. Inject +74 min on the watched train → Project X speaks up: AI disclosure, delay, likely
     amount, "shall I prepare the claim when you arrive?" → presenter: "yes" → arrival re-check → claim card appears.
1:15 Presenter holds a printed past ticket to the camera: "this one was late too" → Project X reads it, checks, says
     "€X owed"; panel shows Grok (reading), Apify (delay), Olostep (cause), rules engine. Then an Austrian regional
     ticket → honest "nothing owed, here's why".
2:00 "Mazed gives it eyes, ears and a voice; Grok reads the ticket; Apify and Olostep bring the evidence; the money is
     calculated by tested code, never by an AI." Name only integrations that actually work.
2:30 Close: "Other travel apps tell you what went wrong. Project X makes it right."
Fallbacks: "Replay of real data, captured HH:MM" labels; a recorded run of the full demo made by 17:30.
</demo_script>

<working_rules>
- Subagents only from milestone 2, for independent pieces (agent/ vs web/), never two on the same files.
- Web search only for Mazed, LiveKit, xAI, Apify and Olostep docs and to check rules. Never invent APIs or legal facts.
- No scope creep (see AGENTS.md). A simple working version beats an impressive broken one.
- Stuck more than ~15 minutes: cut it, note it in Status, move on.
- Feature freeze 16:45. After that only fixes, milestone 5 polish, milestone 6 docs, and helping me record the
  fallback demo video by 17:30. The build window ends at 18:00.
</working_rules>

<definition_of_done>
- With the agent and web running, I can talk to Project X in the browser, show a ticket, hear "€X owed", approve by
  voice, and see the claim pack; the tracking alert speaks up unprompted after "inject delay".
- `uv run pytest` passes offline, including the acceptance test.
- Grok, Apify and Olostep each switch on with their env variable; mocks stay selectable.
</definition_of_done>

<final_report>
1. Which sponsor adapters are real vs mocked, and what's left per adapter.
2. The 3 riskiest things for the live demo and the fallback for each.
3. Anything in AGENTS.md that turned out wrong or unverified.
</final_report>
