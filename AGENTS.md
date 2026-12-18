# Project X — project context

Stable context for every session. The one-time build task is in BUILD_PROMPT.md; visual rules are in UNVIBE.md.
Edit this file only to update the "Commands" and "Status" sections.

## What it is
Project X is a VOICE-FIRST agent that finds, watches for and prepares EU train delay compensation claims.
It runs on Mazed's Percept-1, a full-duplex audio-visual model inside a LiveKit room: the user talks to Project X and
holds tickets up to the camera; Project X talks back, asks at most one question at a time, and speaks up on its own
when a watched train becomes claimable. The screen supports the conversation: transcript, live agent log, money card,
claim pack and watched trips.
Positioning: "Other travel apps tell you what went wrong. We make it right." / "You don't write a prompt. It comes to you."
Event: Grok Build Hackathon Vienna, 18 Dec 2026, build 12:00–18:00. Targets: 1st "Build something cool",
2nd "Build something that can see and talk", and the Mazed challenge. Judges watch a live demo.

## Acceptance test
Ticket shown to the camera → delay detected → proactive spoken alert → user approves by voice → actual arrival
re-checked → claim ready on screen, announced by voice. No typing. Automated at tool level with pytest (scripted tool
sequence + mocks), and demoable live with Mazed.

## Non-negotiables
- No LLM computes money or eligibility (neither Percept-1 nor Grok). The rules engine returns
  `{eligible, amount_cents, rule_id, reason, source_url}`; Percept-1 only speaks what tools return.
- Never invent a delay. Every delay has `source` (`live` | `replayed` | `user_evidence` | `stale`) and `captured_at`.
  If a source fails: "stale" or "Replay of real data, captured HH:MM", never "live".
- "We prepare, you send." Never log into operator accounts, never auto-submit, never show "sent" without proof.
- Every session starts with: "Hi, I'm Project X, an AI assistant." Spoken replies: 1–2 sentences, euro amount first, then one question.
- Never say IBANs, names or addresses aloud; they go only into the on-screen claim pack, typed by the user, never stored or logged.
- Never invent legal facts or sponsor APIs. Read docs before writing a real adapter.
- Keys only in `agent/.env.local` and `web/.env.local` (gitignored); every variable listed in `.env.example`.
- Mocks stay selectable after real adapters exist.
- No scope creep: no rerouting, contact messaging, bookings, telephony/SIP, other transport modes, non-sponsor integrations.

## Stack (decided by Percept-1's requirements)
- **agent/** — Python 3.11+, uv, `livekit-agents~=1.8`, `livekit-plugins-mazed` (wheel from
  https://percept.mazed.ai/downloads/livekit_plugins_mazed-0.1.0-py3-none-any.whl), pytest.
  `AgentSession(llm=mazed.realtime.RealtimeModel(voice=..., keyterms=[...]))` — realtime model mode (NOT PerceptSession),
  so we keep tools, state and events. Do not pass stt/tts/vad/turn detection. Run with `python agent.py dev`
  (console mode is not supported).
- **web/** — LiveKit's React starter (https://github.com/livekit-examples/agent-starter-react), Next.js + Tailwind,
  restyled per UNVIBE.md. Camera on by default. Side panels render events the agent publishes into the room.
- **LiveKit Cloud** project (free tier). LiveKit on localhost does NOT work with Percept-1.
- Storage: JSON file `agent/data/store.json` (gitignored); watches and consents persist and resume on restart.
- Mazed docs (source of truth for the plugin): https://percept.mazed.ai — beta, English only, 2 voices (derek, sophie),
  tool timeout 55 s, tool result ≤ ~14 KB, generate_reply starts within 20 s, no session resumption,
  concurrency limit per key. Voice: "sophie" (change only if I ask).
- Keyterms for RealtimeModel: ["Project X", "ÖBB", "Deutsche Bahn", "DB", "Railjet", "RJ", "RJX", "ICE", "IC", "EC",
  "REX", "S-Bahn", "Nightjet", "Deutschlandticket", "Klimaticket", "BahnCard", "Wien Hauptbahnhof", "Wien Hbf",
  "München Hauptbahnhof", "Salzburg", "Linz", "Graz", "Innsbruck", "Berlin", "Frankfurt", "Hamburg"].
- Dev machine is Windows: commands must work in PowerShell and Git Bash; use `uv` for Python, `npm` for web.
- The web starter needs LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET in `web/.env.local` for its token endpoint;
  follow the starter's README for agent dispatch (agent_name).

## Architecture
```
agent/
  agent.py          entrypoint: AgentSession + RealtimeModel, Agent(instructions, tools), greeting via generate_reply
  instructions.py   the voice persona + rules for speaking (short, euro first, one question, AI disclosure)
  tools.py          @function_tool wrappers only (thin): call domain code, publish events, return short JSON
  engine/           compensation.py (pure), deadlines.py, rules/{EU,DE,AT}.json
  domain/           ticket.py (state machine), journey.py, consent.py
  adapters/         registry.py (env switches) + interface/mock/real per adapter
  watcher.py        background task in the agent process: polls DelaySource, injectable clock; on threshold calls
                    session.generate_reply(instructions=...) so Project X speaks up unprompted
  events.py         publishes UI events into the room (LiveKit text stream / data topic "projectx.events"; check
                    the livekit-agents docs for the current API)
  store.py
  tests/
web/
  app/              call screen (camera + transcript) + panels: agent log, money card, claim pack, watched trips
  components/       panels subscribe to "projectx.events"; "Snap ticket" button sends a camera frame to the agent
                    (LiveKit byte stream / RPC) for read_ticket; demo controls: inject delay, simulate time
fixtures/           tickets/ (+ .expected.json), delays/ (replay with captured_at), real/ (gitignored)
```
UI event shape: `{ id, parent_id, type: "tool"|"decision"|"speech"|"alert"|"claim"|"money", name, sponsor?, label,
data, status: "running"|"done"|"failed", started_at, ended_at }`. Every tool call publishes one, with a
"powered by <sponsor>" label where a sponsor acted.

## Tools (Percept-1 calls these; each returns short JSON; each publishes UI events)
`read_ticket` (latest snapshot → Grok vision → fields; asks to confirm), `identify_journey`, `get_delay`,
`get_delay_cause` (Olostep → Grok classifies), `check_claim` (engine: eligibility + amount + deadline),
`record_consent` (spoken yes → consent record with transcript + time), `prepare_claim` (refuses without consent;
builds the on-screen pack: copy text, operator link, deadline), `watch_train`, `list_money` (totals across tickets).
Tool descriptions tell Percept-1 exactly when to use each and to read out only the returned summary.

## Ticket state model
`scheduled → watching → arrived → on_time | claimable → ready → handed_off | expired`
Side states: `ineligible` (reason), `needs_proof`, `refunded` (no compensation), `below_minimum_batched` (season tickets, filed at ≥ €4).
`deadline_at`; ÖBB also `evidence_deadline_at` (trip + 7 days). Reminders shown on screen 14 and 3 days before the
deadline (and mentioned once by voice when the claim is prepared). Heads-up at +45 min expected ("likely owed ~€X");
spoken alert when expected delay crosses 60; `ready` only after the ACTUAL arrival delay is confirmed.

## Compensation rules (researched 2026-12-18; encode exactly, keep status flags)
EU — Regulation (EU) 2021/782, applies since 7 Jun 2023. status: verified
- Actual arrival delay at FINAL destination: 60–119 min → 25% of the fare paid; ≥120 → 50%. Rerouting that brings it under 60 → nothing.
- Operators may refuse payouts below €4 (exactly €4 pays).
- Refund vs compensation: with ≥60 min expected delay or a cancellation, the passenger chooses a refund OR continuing
  (then compensation if the actual delay qualifies). A refunded trip gets no delay compensation.
- Exclusion: force majeure (extreme weather, natural disasters, third-party trespass). Operator staff strike is NOT force majeure.
- No compensation if told about the delay before buying. Missed connections protected only on a through-ticket.
- Claim goes to the ticket-ISSUING carrier. Deadline 3 months; payment within 1 month.
- Sources: https://eur-lex.europa.eu/EN/legal-content/summary/eu-rail-passengers-rights.html
           https://www.bmv.de/SharedDocs/EN/Articles/E/rights-of-passengers-travelling-by-rail.html
           https://www.evz.de/en/train/passenger-rights/

DE — Deutsche Bahn. status: verified unless marked
- All DB trains (S-Bahn to ICE, night trains); not U-Bahn, tram, bus, taxi.
- Season tickets: flat per 60+ min case — Deutschlandticket/local €1.50 (2nd) / €2.25 (1st); BahnCard 100 €10 / €15;
  paid once cumulative ≥ €4; yearly cap 25% of ticket value.
- Deadline: show 3 months; DB accepts up to 12 months (fallback note). Payout by bank transfer only.
- Submission: DB account / DB Navigator "Entschädigung beantragen", or the passenger rights form.
- Sources: https://www.bahn.de/service/informationen-buchung/fahrgastrechte
           https://int.bahn.de/en/booking-information/passenger-rights/legal-regulations
           https://www.vzhh.de/print/pdf/node/2171 · https://www.bahn.de/bahnbusiness/faq/eu-formular

AT — ÖBB. status: verified unless marked
- Single tickets: 60–119 → 25%, ≥120 → 50% of the single fare; < €4 not paid.
- Only if ≥1 long-distance train (RJ, RJX, IC, EC, ICE, D, NJ, EN). Regional single tickets (S, R, REX) → ineligible, say why.
- Bot path: ÖBB on every ticket, bought online/app, ≥60 min at destination. Delay confirmation online up to 7 days after the trip.
- Klimaticket/annual passes: out of scope, say so. Payout voucher or cash on request (request cash).
- Deadline 3 months (EU). status: unverified for ÖBB specifically.
- Submission: https://www.oebb.at/de/reiseplanung-services/kundenservice/refundierung-chatbot
- Sources: https://www.oebb.at/de/reiseplanung-services/nach-ihrer-reise/fahrgastrechte/zugverspaetungen
           https://www.oebb.at/de/fragen-und-antworten/rechte-pflichten/fahrgastrechte.html

## Sponsors (each behind an adapter with a mock; env switch; all default to mock except Mazed)
| Sponsor | Job | Switch | Keys |
|---|---|---|---|
| **Mazed Percept-1** | The voice agent itself: hears, sees the camera, decides, calls tools, speaks | always on (no mock in the room; tests call tools directly) | `MAZED_API_KEY`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` |
| **Grok (xAI API)** | Precise ticket reading from snapshots (vision → structured fields); classifying disruption notices into a cause | `GROK_MODE=fake\|real` | `XAI_API_KEY`, `XAI_MODEL` (check xAI docs; don't guess base URL or model) |
| **Apify** | Real-time delays via actor `jungle_synthesizer/deutsche-bahn-timetable-scraper` (DE + AT routes); rules-page change check | `DELAY_PROVIDER=replay\|apify`, `RULES_WATCH=mock\|apify` | `APIFY_TOKEN` |
| **Olostep** | Fetch operator disruption notices + ÖBB online delay confirmation | `CAUSE_PROVIDER=mock\|olostep` | `OLOSTEP_API_KEY` |
Tools must answer within 55 s: start Apify runs early (e.g. when the ticket is confirmed), cache results, and return
"still checking" rather than block. No other integrations.

## Demo seeds (amounts come from the engine, never hand-written)
1. ÖBB RJ Wien Hbf → München Hbf, €59, +78 min → claimable 25%, cross-border, claim to ÖBB.
2. DB ICE, €89.90, +130 min → 50%.
3. DB ICE on time → nothing owed.
4. ÖBB REX regional single ticket, +70 min → ineligible, explained.
5. DB IC, +95 min, cause "weather" → excluded (force majeure), explained.
6. Deutschlandticket, +65 min → €1.50 → below_minimum_batched.
7. ÖBB RJ departing in the future → watch → Project X speaks up unprompted (inject +74 min).
Each seed: a printable ticket (PDF/PNG in fixtures/tickets/) + `.expected.json` + replay delay JSON with captured_at.
Printed copies are held to the camera in the demo. In `GROK_MODE=fake`, read_ticket can't see the image: the web demo
controls include a "This is seed N" picker that tells the agent which `.expected.json` to return.

## Real tickets (standing instruction)
Tickets in `fixtures/real/` (gitignored) replace seeds with the same scenario number. When one has no `.expected.json`:
parse it, ask the user for the actual delay + evidence if unknown (`source: "user_evidence"`), then run
`uv run python -m agent.seed_sync`, which recomputes outcomes and rewrites the README demo table
(between `<!-- seeds:start -->` and `<!-- seeds:end -->`). A test fails if README and engine disagree.

## Conventions
- Money as integer cents; UTC internally, Europe/Vienna on screen and in speech.
- Every engine decision shows `rule_id` + source link on screen.
- Visual design follows UNVIBE.md (this file wins on conflict). The euro amount is the one place the accent colour must appear.
- Failure states always say why and what to do next, both spoken (short) and on screen (full).
- Commit after every milestone.

## Commands
- `cd agent && uv run python agent.py dev` — agent worker
- `cd web && npm run dev` — front end at http://localhost:3000
- `cd agent && uv run pytest`
- `cd agent && uv run python seed_sync.py` (or `uv run --project agent python -m agent.seed_sync` from the root): rewrite the README demo table
- `cd agent && uv run python print_tickets.py`: regenerate the printable seed tickets (SVG)

## Status
- M6 done: `seed_sync` recomputes all 7 seeds with the engine (seed 7 through the watcher: inject +74, yes, arrival) and rewrites the README table; `fixtures/real/seed-N.expected.json` (+ `.delay.json`) replaces a seed. `tests/test_seed_sync.py` fails if README and engine disagree. README covers setup, env vars, the demo script (naming only working integrations) and real vs mocked; PLUGIN.md covers each adapter. 42 tests pass offline.
- M5 polish: the welcome screen and panel carry "Other travel apps tell you what went wrong. We make it right." The LiveKit starter header (uppercase label, logo) is gone; credit is in the footer. The amount card shows the delay source and captured time. Failed steps say "Failed:" in text, and checks in progress say "Checking:". Panel controls are 44 px with hover, pressed and a visible focus ring. Reduced motion is respected, and the view fade is 300 ms eased. The accent stays on the euro amount. Contrast (calculated): text 19.8:1, muted 4.74:1, money 6.67:1 (dark 11.55:1), failed 4.77:1. Fonts are unchanged: Public Sans for text (plain, legible, not on the banned list) and Commit Mono from the starter. `tsc` is clean. Not yet checked by eye at 390 px or 1440 px.
- Seed delays are now labelled "Demo data, captured HH:MM" on screen and in speech (fixtures carry `"demo": true`). An Apify run showed the seed trains are not in DB's timetable, so "Replay of real data" was wrong for them. The injected +74 min uses the same label. "Replay of real data" is kept only for genuinely captured replays.
- M4 Olostep cut, cause stays on mock. The Olostep API works (POST /v1/scrapes, 1 credit, 5–17 s), but no operator page found gives scrapeable per-train causes: verkehrslage.db.info is a map with no messages in the scraped view (even with a 9 s render wait), and the oebb.at home and traffic-info pages render to a few hundred characters. Grok cause classification has no notice text to classify, so it is not wired. RulesWatch (Apify) was not built. `CAUSE_PROVIDER=olostep` is still accepted and the screen says Olostep is not connected.
- M4 Apify DelaySource wired (`DELAY_PROVIDER=apify`, `adapters/apify_delay.py`). It starts the run when a real ticket is confirmed, `get_delay` waits at most 40 s and otherwise says "still checking", results are cached, and watched real trains re-check at most every 5 min. Three real runs on 18 Dec (Wien→München yesterday and now, Berlin→München now) found the trains (~30 s per run) but `arrival_time_realtime` was always empty, so the actor gives the timetable, not live delays. The adapter then says "Apify found ICE 166, but DB has no live arrival data" and asks for the minutes; it never invents one. Demo seeds are not in DB's timetable (no RJ 61 at 08:10), so they keep their replay label. Contract test uses a real captured result (`fixtures/apify/`).
- M3 done: `watch_train` and a background watcher (injectable clock, polls every 2 s) track a future train. The demo controls "Inject +74 min" (watches seed 7 if nothing is watched) and "Skip to arrival" drive it. Expected ≥45 min shows a heads-up on screen; ≥60 min makes Project X speak up unprompted with the engine's likely amount. A spoken yes before arrival is stored; at arrival the delay is re-checked, the engine decides, and the claim pack is prepared and announced. Watches and consents persist in `agent/data/store.json` and resume on restart. The injected delay is labelled "Demo injection, captured HH:MM", never "live". The acceptance test (`tests/test_acceptance.py`) passes; 35 tests pass offline. The app now runs on http://localhost:3000.
- Shown tickets: Snap sends a camera frame to Grok. If the photo matches a demo seed, the rules engine prices that replay delay. Otherwise Project X asks for the arrival minutes and prices those as user evidence. A spoken yes is still required before the claim pack. Apify and Olostep stay unwired, so the screen still says the delay is a replay or from the user.
- M2 done: the voice tools and the side panels are in. Seed 1 shows €14.75 from the rules engine, with "Replay of real data, captured 12:00" and the rule link. A spoken yes is required before the claim pack. Grok's real ticket reader calls the xAI responses API; Apify and Olostep are selected in env but not connected yet, so delay and cause stay on replay and mock and the screen says so. The app is on http://localhost:3001 because port 3000 is already in use. Mazed allows 5 concurrent sessions on this key.
- M1 done: the rules engine decides eligibility and the euro amount in code. pytest covers 59/60/119/120 minutes, exactly €4, a fare under €4, a blank price, a refunded trip, weather versus a staff strike, and an ÖBB regional ticket. 17 tests pass offline.
- M0 done: Mazed hello-world is live. Worker name `project-x` registers on LiveKit Cloud. The web app starts the camera with the call, greets with the AI disclosure, and `ping_project_x` runs when the user says hello. `uv run pytest` passes. Port 3000 was already taken, so the app came up on http://localhost:3001.
- `python agent.py dev` still works on livekit-agents 1.9; the CLI warns that dev mode is deprecated.
- Rule spot-check (unchanged, not encoded differently): DB's own page offers a voucher or a bank payout for delay compensation; bank-transfer-only is stated for a withdrawn trip. ÖBB also names Cityjet Xpress (CJX) with S, R and REX as regional trains that are not compensated on their own.
