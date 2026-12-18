# Project X

Other travel apps tell you what went wrong. We make it right.

Project X is a voice agent for EU train delay compensation. You talk to it and hold your ticket up to the
camera. It reads the ticket, checks the delay against the EU, DB and ÖBB rules, and prepares the claim for you
to send. It watches future trains and speaks up on its own when one becomes claimable. It never sends a claim
itself, and no AI model decides an amount: tested Python code does.

Built at the Grok Build Hackathon Vienna, 18 Dec 2026.

## What is real and what is mocked

| Part | Status | What it does here |
|---|---|---|
| Mazed Percept-1 (via LiveKit Cloud) | Real | Hears, sees the camera, calls the tools, speaks. Voice "sophie". |
| Grok (xAI responses API) | Real (`GROK_MODE=real`) | Reads a snapped ticket photo into fields. Mock: the "Seed N" buttons. |
| Apify, actor `jungle_synthesizer/deutsche-bahn-timetable-scraper` | Real (`DELAY_PROVIDER=apify`) | Finds the ticket's train in DB's timetable. In our runs it returned no realtime arrival data, so Project X says so and asks for the minutes instead of guessing. |
| Olostep | Mocked (`CAUSE_PROVIDER=mock`) | The API works, but we found no operator page with scrapeable per-train causes. The cause comes from the seed fixture. |
| Apify rules-page watch | Not built | `RULES_WATCH` is accepted and ignored. |
| Rules engine | Real, tested | EU 2021/782, DB and ÖBB rules in `agent/engine/`. Returns eligibility, cents, rule id, reason and source link. |

Delays are always labelled with their source and capture time: "Live", "From you", "Stale" or
"Demo data, captured HH:MM". The seed tickets and their delays are demo data, not real trains.

## Setup

You need Python 3.11+ with [uv](https://docs.astral.sh/uv/), Node 20+ with npm, a LiveKit Cloud project
(free tier; LiveKit on localhost does not work with Percept-1) and a Mazed Percept-1 key.

1. Copy `.env.example` to `agent/.env.local` and fill it in. Copy the `LIVEKIT_*` lines to `web/.env.local`
   and add `AGENT_NAME=project-x`. Both files are gitignored; never commit them.
2. Install and run, each in its own terminal:

   ```
   cd agent && uv sync && uv run python agent.py dev
   cd web && npm install && npm run dev
   ```

3. Open http://localhost:3000 (Next.js picks 3001 if 3000 is taken) and press "Start the call". Allow the
   camera and microphone.

| Variable | Where | Values |
|---|---|---|
| `MAZED_API_KEY` | agent | Percept-1 key (concurrency is limited per key) |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | agent and web | LiveKit Cloud project |
| `AGENT_NAME` | web | `project-x` |
| `GROK_MODE` | agent | `fake` (default) or `real` |
| `XAI_API_KEY`, `XAI_MODEL`, `XAI_BASE_URL` | agent | for `GROK_MODE=real` |
| `DELAY_PROVIDER` | agent | `replay` (default) or `apify` |
| `APIFY_TOKEN` | agent | for `DELAY_PROVIDER=apify` (each run costs about $0.10) |
| `CAUSE_PROVIDER`, `OLOSTEP_API_KEY` | agent | `mock` (default); `olostep` is not connected |
| `RULES_WATCH` | agent | `mock`; not built |

Tests run offline: `cd agent && uv run pytest`.

## Demo script (about 2:30)

Before you start: print `fixtures/tickets/seed-1.svg` and `seed-4.svg` (open them in a browser, print at 100%),
start both processes, open the call.

1. **Hook (0:00).** "Raise your hand if a train made you late this year. You were probably owed money and
   never claimed it."
2. **It speaks up (0:30).** Say "watch my trip" (or press "Track my trip"), press "Seed 7" (RJX 166, 18:30) and
   say "yes" to watching it. Press "Allow alerts". Open http://localhost:3000/control in a second tab and stay
   there. Press "Inject +74 min": the agent log shows a provisional claim (€14.75, "final after arrival") and the
   next best connection in parallel, and a browser notification appears ("Project X: your train is delayed").
   Click it: the call tab comes back, the voice view pulses once and Project X explains the delay and the faster
   ICE (sample data) and asks: switch, stay on and claim, or refund instead? Say "stay on and claim". Press "Skip
   to arrival": the arrival is re-checked and the claim pack is announced. Say "voucher": the pack now asks for
   an ÖBB voucher (valid 10 years). Nothing is ever booked or sent.
   Keyboard shortcuts in the call tab: Alt+Shift+I injects, Alt+Shift+A skips to arrival.
3. **Show a ticket (1:15).** Hold the printed seed 1 ticket to the camera and press "Snap ticket". Grok reads
   it, the delay is shown as demo data, and Project X says "€14.75 is owed". Then the ÖBB REX ticket (seed 4):
   "nothing owed", with the reason: a regional single ticket needs a long-distance train.
4. **How it works (2:00).** "Mazed gives it eyes, ears and a voice. Grok reads the ticket. Apify checks the
   train against DB's timetable. The money is calculated by tested code, never by an AI."
5. **Close (2:30).** "Other travel apps tell you what went wrong. Project X makes it right."

Fallbacks: if the photo read fails, press "Seed 1" or "Seed 4" instead. The seed buttons and the demo
controls do not depend on Grok or Apify.

## Demo seeds

Amounts come from the rules engine. This table is generated: run `cd agent && uv run python seed_sync.py`
after changing a seed or adding a real ticket in `fixtures/real/`. A test fails if it drifts.

<!-- seeds:start -->
| Seed | Ticket | Fare | Delay (min) | Owed | Rules engine outcome |
|---|---|---|---|---|---|
| 1 (demo data) | RJ 61, Wien Hbf → München Hbf | €59.00 | 78 | €14.75 | claimable (EU-2021-782-25) |
| 2 (demo data) | ICE 703, Berlin Hbf → München Hbf | €89.90 | 130 | €44.95 | claimable (EU-2021-782-50) |
| 3 (demo data) | ICE 804, Hamburg Hbf → Berlin Hbf | €45.00 | 8 | nothing | on time (EU-2021-782-UNDER-60) |
| 4 (demo data) | REX 1, Wien Hbf → Tulln | €8.40 | 70 | nothing | ineligible (AT-REGIONAL) |
| 5 (demo data) | IC 128, München Hbf → Salzburg | €39.90 | 95 | nothing | ineligible (EU-2021-782-FORCE-MAJEURE) |
| 6 (demo data) | S7, Berlin Hbf → Potsdam | deutschlandticket | 65 | €1.50 | below minimum batched (DE-SEASON-LOCAL) |
| 7 (demo data) | RJX 166, Wien Hbf → München Hbf | €59.00 | 74 | €14.75 | Watched; with the demo +74 min it speaks up, then ready at arrival (EU-2021-782-25) |
<!-- seeds:end -->

## Layout

- `agent/` LiveKit worker: `agent.py` (session, demo controls, ticket photos), `tools.py` (the voice tools),
  `cases.py` (claim flow), `watcher.py` (watched trains), `engine/` (rules), `adapters/` (Grok, Apify).
- `web/` LiveKit React starter: call screen plus `components/app/claim-panels.tsx`.
- `fixtures/` seed tickets (`.expected.json` and printable `.svg`), delays, causes, a captured Apify result.
- See [PLUGIN.md](PLUGIN.md) for each sponsor adapter.
