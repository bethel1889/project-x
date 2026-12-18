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

## Trip modes, live rescue and notifications
Time-box: done by 16:40, feature freeze 16:45. Don't break what works; run the acceptance test after each step.
No phone calls, SMS, booking or payments.

1. **Two modes at the start.** After the greeting Project X asks by voice: "Do you want me to find money from
   past trips, or watch the trip you're on now?" Two matching buttons on the voice screen do the same.
   "Find claims" = the existing reporting flow. "Track my trip" = the user shows or describes the ticket → watch it
   (existing watcher).
2. **Notification permission when a future trip is added.** When a watch is created, Project X asks: "Should I alert
   you if this train is delayed, even when you're in another tab?" On yes, the app requests browser notification
   permission from a button click (browsers require a user gesture): an "Allow alerts" button appears with the
   question. The answer is recorded as a consent record. If permission is denied or unsupported, say so once and rely
   on the in-app alert only.
3. **When a tracked trip is delayed** (expected delay crosses 60 min, or a cancellation), run in parallel, each
   publishing its own steps to the agent log:
   a) **Provisional claim** via the engine using the EXPECTED delay, marked "provisional – final after arrival". It
      becomes "ready" only after the actual arrival delay is confirmed.
   b) **Next best connection:** new tool `find_alternatives` using the Apify DB actor's journey search (same
      APIFY_TOKEN; read the actor's docs, don't guess). From the current or next station to the final destination,
      departing from now. Rank by arrival time, then fewer changes. Return at most 2 options plus "stay on" with its
      expected arrival, each with "source: Apify, captured HH:MM". Never invent a connection; if the search fails, say
      so and offer "stay on". Ticket validity: EU 2021/782 lets the passenger continue by rerouting at the earliest
      opportunity under comparable conditions, or take a refund, when ≥60 min delay at the final destination is
      expected. Same operator's long-distance trains on the same route → "likely covered, confirm with staff"; other
      operators or train types → "may need staff approval". Mark unverified points. Apify must not block a tool past
      55 s: start the search when the alert fires, cache, return "still searching" if needed.
4. **Alerting the user.** When a) and b) are done (or after 40 s with whatever is ready):
   - Page visible: Project X speaks up right away (ion cloud "Calling" state: one bright pulse, then speaking).
   - Page hidden (other tab, minimised): browser notification, title "Project X: your train is delayed", body like
     "RJX 166 now ~74 min late. You may be owed ~€X. Tap to talk." (amount from the engine). Also flash the tab title
     and play a short soft chime once. Clicking the notification focuses the tab and opens the voice screen; Project
     X then speaks up. Don't speak to an empty room: wait until the page is visible (Page Visibility API), then call
     generate_reply.
   - If the user doesn't return within 5 minutes, keep the alert waiting on screen; never repeat a notification more
     than once.
   - Example speech: "Your Railjet will now arrive about 74 minutes late. If that holds, you're owed about €X and I've
     prepared the claim. There's also a faster option: the ICE at 19:12 gets you to Munich at 22:05. Do you want to
     switch, stay on, or get a refund instead?"
   - Choices by voice and buttons: **switch** (show the plan; nothing is booked), **stay on**, **refund instead**.
     Refund: a refunded trip gets no delay compensation; say so in one sentence before the user confirms. Switch:
     recalculate from the ACTUAL arrival on the new train; if the delay ends up under 60 min, nothing is owed; say so
     honestly.
5. **Payout choice: cash or ticket voucher.** When a claim is ready: "Paid to your bank, or as a voucher for your next
   ticket?" ÖBB: voucher available, valid 10 years, usable on ÖBB passenger services (source:
   https://oebb.at/en/fragen-und-antworten/rechte-pflichten/fahrgastrechte); the claim pack then says "request payout
   as ÖBB voucher". DB online claims: bank transfer only (source in rules/DE.json); explain if the user asks for a
   voucher. Project X never buys a ticket. Default: cash.
6. **Demo and tests.** Seed 7 (RJX 166 Wien → München, today 18:30) is the tracking demo: add ticket → allow alerts →
   switch to another tab → inject +74 min (demo controls also via a URL or keyboard shortcut so it works while the tab
   is hidden, e.g. a small second "control" tab) → notification → click → Project X speaks → choice. Add
   `fixtures/alternatives/seed-7.json` (`"synthetic": true`, labelled "Sample data") as the fallback when Apify is
   off or fails. Extend the acceptance test: track → alert consent → inject delay → provisional claim + alternatives
   in parallel → alert (visible case) → choice "stay on" → arrival re-check → claim ready → payout "voucher" (ÖBB).
   Tests: refund → no compensation; switch to a faster train → delay under 60 → nothing owed; DB + voucher → bank
   transfer only explained; hidden page → notification sent, no speech until visible; declined permission → in-app
   alert only.

Cut order if short on time: voucher choice, then the refund option, then live Apify alternatives (keep the
fixture). Never cut the two modes, the parallel claim + alternatives, or the alert.

Open points found while adding this section (to settle before encoding, not changed here):
- DB voucher: the Status spot-check found DB's own page offers a voucher OR a bank payout for delay compensation;
  bank-transfer-only is stated for a withdrawn trip. Item 5 says DB online = bank only. status: conflicting.
- ÖBB voucher "valid 10 years": status: unverified (source page not yet read).
- Seed 7 changes from RJ 63 at 20:30 to RJX 166 at 18:30; the fixture, printed ticket and README table follow.
  RJX 166 itself is not checked against the timetable (Apify listed ICE 166 at 13:28 on this route today).
- The engine gives €14.75 for 74 min on a €59 fare; the "~€12" in the example text was illustrative.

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
- Trip modes, live rescue and notifications done (15:40), nothing cut. The greeting asks the mode question, and the "Find claims" and "Track my trip" buttons do the same (`set_mode`). A new watch asks about alerts; the "Allow alerts" button requests browser permission, and the answer is stored in `store.json` under `alert_consents`. "Denied" or "unsupported" is said once, and alerts then stay in the app. At ≥60 min the provisional claim ("Provisional – final after arrival") and `find_alternatives` run in parallel (Apify for real trains, the "Sample data" fixture for seeds, 35 s cap). If the page is visible, there is one "calling" pulse and speech. If it is hidden, there is one notification, a flashing title and one chime, and speech waits for the visibility signal. Choices are switch, stay on and refund (a refund pays nothing and says so first; a switch is recalculated from the new train's arrival). Payout is bank (default) or voucher: ÖBB voucher valid 10 years on ÖBB services; DB offers a voucher or a payout, validity not stated (both verified on the operators' pages 18 Dec, now in AT.json and DE.json). The `/control` tab drives the demo while the call tab is hidden. Seed 7 is now RJX 166 at 18:30. Also fixed: a photographed seed ticket lost its seed marker, so Apify would have searched for a train that doesn't exist. 49 tests pass. A live LiveKit run confirmed the mode question, no speech while hidden, the pulse and speech on return, switch, and nothing owed. Not checked live: the real browser notification and the chime, which need a person at the browser.
- Full check 15:25: a headless participant joined a LiveKit Cloud room with real Mazed and Grok. Greeting with disclosure → snapped printed seed 1 (Grok, 7 s) → €14.75 → Seed 4 → AT-REGIONAL → inject +74 → unprompted spoken alert → skip to arrival → €14.75. Fixed: a snapped seed 1 was matched to seed 7 (same route); matching now compares train-number digits and departure time. The web sources had CRLF from the scaffold, which failed `next build` (prettier); they are now LF and `npm run build` passes. pytest 43 passed, `tsc` clean, eslint 0 errors. The welcome screen was checked at 390 px and 1440 px. Not tested: the call screen by eye in a real browser, and a spoken "yes" (needs a microphone).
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
