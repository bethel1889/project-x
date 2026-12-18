# Sponsor adapters

Each sponsor sits behind an env switch with a mock that stays selectable. Switches are read in
`agent/adapters/registry.py`. No adapter computes money or eligibility; the rules engine does.

## Mazed Percept-1: the voice agent

- **Interface:** `AgentSession(llm=mazed.realtime.RealtimeModel(voice="sophie", keyterms=KEYTERMS))` in
  `agent/agent.py`, with the tools from `agent/tools.py`. Proactive speech goes through
  `session.generate_reply(instructions=...)`.
- **Switch:** always on. There is no mock in the room; tests call the tools directly.
- **Keys:** `MAZED_API_KEY`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
- **Tests:** `tests/test_reporting.py` (tools), `tests/test_acceptance.py` (watch → alert → yes → arrival → claim).
- **UI:** the call view, the transcript and every spoken reply.
- **Status:** real. Five concurrent sessions per key. Tool timeout 55 s.

## Grok (xAI): ticket reading

- **Interface:** `read_ticket_image(image: bytes, mime="image/jpeg") -> dict` in `adapters/grok_real.py`.
  It returns ticket fields only (`operator`, `origin`, `destination`, `categories`, `train_number`,
  `fare_cents`, `ticket_kind`, `travel_class`, `departure_at`, `scheduled_arrival_at`); a missing field is
  null. It never returns a delay, a cause or an amount.
- **Mock:** `GROK_MODE=fake`. The "Seed N" buttons supply `fixtures/tickets/seed-N.expected.json`.
- **Switch:** `GROK_MODE=fake|real`. Keys: `XAI_API_KEY`, `XAI_MODEL`, optional `XAI_BASE_URL`.
- **Contract test:** `test_grok_json_is_parsed_without_inventing_a_delay`.
- **UI:** "Snap ticket" sends a camera frame; the agent log shows "powered by Grok".
- **Status:** real for reading tickets. Cause classification is not wired (there is no notice text; see Olostep).

## Apify: delay source

- **Interface:** `adapters/apify_delay.py`.
  - `start(fields, max_age_seconds=None) -> bool` starts or reuses a run for the trip.
  - `fetch(fields, wait_seconds) -> dict` never waits longer than `wait_seconds`. It returns
    `{"status": "live", "delay_minutes", "source": "live", "captured_at", "train"}` or a status of
    `checking`, `no_realtime`, `no_match`, `cancelled`, `failed` or `no_ticket_time`, each with a `summary`.
- **Actor:** `jungle_synthesizer/deutsche-bahn-timetable-scraper`, an A-to-B journey search (origin,
  destination, date, time). The delay is the realtime arrival minus the planned arrival at the final destination.
- **Mock:** `DELAY_PROVIDER=replay`. Seed delays come from `fixtures/delays/seed-N.json`, labelled
  "Demo data, captured HH:MM".
- **Switch:** `DELAY_PROVIDER=replay|apify`. Key: `APIFY_TOKEN`. Cost: about $0.10 per run, 30 s per run.
- **Timing:** the run starts when a real ticket is confirmed, `get_delay` waits at most 40 s, results are
  cached, and a watched real train is re-checked at most every 5 minutes.
- **Contract test:** `tests/test_apify_delay.py`, using a real captured result in `fixtures/apify/`.
- **UI:** the agent log ("powered by Apify"), the delay line under the amount, and the watched trips panel.
- **Status:** real, with a limit. In three runs on 18 Dec 2026 the actor found the trains but returned no
  realtime arrival, even for trains running at the time. Project X then says DB has no live data and asks
  for the minutes. Demo seeds are not in DB's timetable, so they keep their demo data.

## Apify: next best connection (`find_alternatives`)

- **Interface:** `adapters/alternatives.py`.
  - `start(ticket_id, fields, now)` starts the journey search when the delay alert fires.
  - `find(ticket_id, fields, delay_minutes, now, wait_seconds) -> dict` returns at most 2 options that arrive
    before staying on, ranked by arrival time and then fewer changes, plus `stay_on`. Each option carries
    `coverage` ("Likely covered… / May need staff approval", both marked unverified) and `source_label`.
  - If the search is still running it returns `status: "searching"`; if it fails it says so and offers
    "stay on" only. It never invents a connection.
- **Actor:** the same DB journey search (origin, destination, date, time). We don't know where the train is,
  so the search starts at the ticket's departure station; this is noted as unverified.
- **Mock:** `fixtures/alternatives/seed-N.json`, `"synthetic": true`, shown as "Sample data, captured HH:MM".
  Demo seeds always use it, because they are not real trains.
- **Timing:** the watcher runs this in parallel with the provisional claim and alerts with whatever is ready
  after 35 s.
- **Tests:** `tests/test_acceptance.py` (switch to a faster train means nothing is owed).
- **UI:** the agent log, plus the alert card with Switch, Stay on and Refund instead buttons.

## Olostep: disruption cause

- **Intended interface:** fetch an operator disruption notice for the trip (`POST /v1/scrapes`), then have
  Grok classify it into a cause for the rules engine (for example weather, which is force majeure, or a
  staff strike, which is not).
- **Mock:** `CAUSE_PROVIDER=mock`. The cause comes from `fixtures/causes/seed-N.json`.
- **Switch:** `CAUSE_PROVIDER=mock|olostep`. Key: `OLOSTEP_API_KEY`.
- **UI:** the `get_delay_cause` line in the agent log. With `olostep` selected it says "olostep is not
  connected yet".
- **Status:** mocked. The API works (1 credit per scrape, 5–17 s). But verkehrslage.db.info is a map
  with no messages in the scraped view, and the oebb.at traffic pages render to a few hundred characters.
  So there is no per-train notice to classify yet.

## Apify: rules-page watch

- **Switch:** `RULES_WATCH=mock|apify`.
- **Status:** not built. The value is accepted and ignored.
