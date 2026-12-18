"""In-memory claim flow. Tools stay thin; this module is what the tests call."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from adapters.registry import load_cause, load_delay, load_seed
from domain.consent import Consent
from domain.journey import Journey
from domain.ticket import Ticket
from engine.compensation import check_claim, rules
from engine.deadlines import claim_deadline, evidence_deadline
from engine.facts import Decision, TicketFacts

VIENNA = ZoneInfo("Europe/Vienna")

LINKS = {
    "oebb": "https://www.oebb.at/de/reiseplanung-services/kundenservice/refundierung-chatbot",
    "db": "https://www.bahn.de/service/informationen-buchung/fahrgastrechte",
}


def euros(cents: int) -> str:
    return f"€{cents / 100:.2f}"


def _parse(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def vienna_label(moment: datetime) -> str:
    return moment.astimezone(VIENNA).strftime("%H:%M")


def vienna_day(moment: datetime) -> str:
    return moment.astimezone(VIENNA).strftime("%d %b %Y")


@dataclass
class Case:
    ticket: Ticket
    fields: dict
    journey: Journey | None = None
    delay: dict | None = None
    cause: dict | None = None
    decision: Decision | None = None
    pack: dict | None = None
    consent: Consent | None = None
    route_choice: str | None = None  # stay | switch | refund
    switched_to: dict | None = None
    payout: str = "bank"  # bank (default) | voucher


@dataclass
class Book:
    cases: dict[str, Case] = field(default_factory=dict)
    active_id: str | None = None
    seed: int | None = None
    snapshot: bytes | None = None

    @property
    def active(self) -> Case | None:
        if self.active_id is None:
            return None
        return self.cases.get(self.active_id)


def _case_id(fields: dict) -> str:
    seed = fields.get("seed")
    if seed is not None:
        return f"seed-{seed}"
    return f"{fields.get('operator')}-{fields.get('train_number') or fields.get('origin')}"


def open_ticket(book: Book, fields: dict, *, now: datetime, reader: str) -> dict:
    case_id = _case_id(fields)
    ticket = Ticket(case_id)
    book.cases[case_id] = Case(ticket=ticket, fields=fields)
    book.active_id = case_id
    route = f"{fields.get('origin')} to {fields.get('destination')}"
    train = " ".join(fields.get("categories") or []) or "train"
    fare = fields.get("fare_cents")
    fare_text = euros(fare) if isinstance(fare, int) else "a fare I could not see"
    return {
        "ok": True,
        "ticket_id": case_id,
        "reader": reader,
        "summary": (
            f"I read a {train} from {route}, fare {fare_text}. "
            "Is that the ticket you mean?"
        ),
        "fields": fields,
    }


def identify_journey(book: Book, *, now: datetime) -> dict:
    case = book.active
    if case is None:
        return {"ok": False, "summary": "I do not have a ticket yet. Hold it up, or pick a demo seed."}
    if case.journey is not None and case.ticket.state not in {"scheduled", "watching"}:
        return {
            "ok": True,
            "ticket_id": case.ticket.ticket_id,
            "state": case.ticket.state,
            "summary": (
                f"Confirmed: {case.journey.origin} to {case.journey.destination}. "
                "I will check the delay next."
            ),
        }
    fields = case.fields
    try:
        departure = _parse(fields["departure_at"])
        arrival = _parse(fields["scheduled_arrival_at"])
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "summary": "I could not see the departure or arrival time. Hold the ticket steady, or pick a demo seed.",
        }
    journey = Journey(
        operator=fields["operator"],
        origin=fields["origin"],
        destination=fields["destination"],
        categories=tuple(fields.get("categories") or ()),
        departure_at=departure,
        scheduled_arrival_at=arrival,
    )
    case.journey = journey
    if departure > now:
        if case.ticket.state == "scheduled":
            case.ticket.watch()
        when = departure.astimezone(VIENNA).strftime("%H:%M")
        return {
            "ok": True,
            "ticket_id": case.ticket.ticket_id,
            "state": case.ticket.state,
            "summary": f"This {journey.origin} to {journey.destination} train leaves at {when}. Shall I watch it?",
        }
    if case.ticket.state in {"scheduled", "watching"}:
        case.ticket.arrive()
    return {
        "ok": True,
        "ticket_id": case.ticket.ticket_id,
        "state": case.ticket.state,
        "summary": (
            f"Confirmed: {journey.origin} to {journey.destination}. "
            "I will check the delay next."
        ),
    }


def attach_delay(book: Book, delay: dict) -> dict:
    case = book.active
    if case is None or case.journey is None:
        return {"ok": False, "summary": "Confirm the ticket before I check the delay."}
    case.delay = delay
    captured = _parse(delay["captured_at"])
    source = delay.get("source", "replayed")
    clock = vienna_label(captured)
    if delay.get("demo"):
        # Seed fixtures are made up for the demo; never call them real data.
        label = f"Demo data, captured {clock}"
    elif source == "user_evidence":
        label = f"From you, captured {clock}"
    elif source == "live":
        label = f"Live, captured {clock}"
    elif source == "stale":
        label = f"Stale, captured {clock}"
    else:
        label = f"Replay of real data, captured {clock}"
    minutes = int(delay["delay_minutes"])
    summary = f"The recorded delay is {minutes} minutes. {label}."
    if delay.get("unwired"):
        summary += f" {delay['unwired']} is not connected yet."
    return {
        "ok": True,
        "delay_minutes": minutes,
        "source": delay.get("source", "replayed"),
        "captured_at": delay["captured_at"],
        "label": label,
        "summary": summary,
    }


def attach_cause(book: Book, cause: dict) -> dict:
    case = book.active
    if case is None or case.delay is None:
        return {"ok": False, "summary": "I need the delay before the disruption notice."}
    case.cause = cause
    text = cause.get("summary") or "No disruption notice."
    if cause.get("unwired"):
        text = f"{text} {cause['unwired']} is not connected yet."
    return {
        "ok": True,
        "cause": cause.get("cause"),
        "source": cause.get("source", "mock"),
        "summary": text,
    }


def _facts(case: Case, now: datetime) -> TicketFacts:
    assert case.journey is not None
    assert case.delay is not None
    cause = None
    if case.cause and case.cause.get("cause"):
        cause = str(case.cause["cause"])
    confirmed = case.journey.departure_at <= now
    return TicketFacts(
        operator=case.fields["operator"],
        fare_cents=case.fields.get("fare_cents"),
        delay_minutes=int(case.delay["delay_minutes"]),
        categories=tuple(case.fields.get("categories") or ()),
        ticket_kind=case.fields.get("ticket_kind") or "single",
        travel_class=int(case.fields.get("travel_class") or 2),
        refunded=bool(case.fields.get("refunded")),
        cause=cause,
        delay_confirmed=confirmed,
    )


def assess(book: Book, *, now: datetime) -> dict:
    case = book.active
    if case is None or case.journey is None or case.delay is None:
        return {"ok": False, "summary": "I still need the ticket and the delay."}
    if case.ticket.state == "watching":
        return {
            "ok": True,
            "state": "watching",
            "summary": "This train has not arrived, so there is no claim yet.",
        }
    if case.decision is not None and case.ticket.state != "arrived":
        return _decision_payload(case.decision, case.ticket.state)
    decision = case.ticket.assess(_facts(case, now))
    case.decision = decision
    return _decision_payload(decision, decision.state)


def _decision_payload(decision: Decision, state: str) -> dict:
    return {
        "ok": True,
        "eligible": decision.eligible,
        "amount_cents": decision.amount_cents,
        "rule_id": decision.rule_id,
        "reason": decision.reason,
        "source_url": decision.source_url,
        "state": state,
        "summary": _spoken(decision),
    }


def _spoken(decision: Decision) -> str:
    if decision.state == "claimable":
        return f"{decision.reason} Shall I prepare the claim?"
    if decision.state == "below_minimum_batched":
        return f"{euros(decision.amount_cents)} is on the list. {decision.reason}"
    if decision.amount_cents and decision.state == "watching":
        return f"Likely about {euros(decision.amount_cents)}. {decision.reason}"
    return decision.reason


def expected_decision(case: Case, *, now: datetime) -> Decision | None:
    """Engine preview for a watched train: the delay is expected, not confirmed."""
    if case.journey is None or case.delay is None:
        return None
    return check_claim(replace(_facts(case, now), delay_confirmed=False))


def _awaiting_arrival(case: Case, now: datetime) -> bool:
    if case.ticket.state != "watching":
        return False
    preview = expected_decision(case, now=now)
    return preview is not None and preview.amount_cents > 0


def record_consent(book: Book, *, granted: bool, transcript: str, now: datetime) -> dict:
    case = book.active
    early = case is not None and _awaiting_arrival(case, now)
    if case is None or (not early and (case.decision is None or case.ticket.state != "claimable")):
        return {"ok": False, "summary": "There is no payable claim to approve yet."}
    if not granted:
        return {"ok": True, "summary": "All right, I will not prepare it."}
    if early:
        case.consent = Consent(
            ticket_id=case.ticket.ticket_id,
            transcript=transcript.strip(),
            consented_at=now,
            granted=True,
        )
        return {
            "ok": True,
            "state": "watching",
            "summary": "Noted. I will prepare it once the actual arrival is confirmed.",
        }
    case.consent = Consent(
        ticket_id=case.ticket.ticket_id,
        transcript=transcript.strip(),
        consented_at=now,
        granted=True,
    )
    return {"ok": True, "summary": "Noted. I am preparing the claim on screen."}


def prepare_claim(book: Book, *, now: datetime) -> dict:
    case = book.active
    if case is None or case.decision is None or case.journey is None:
        return {"ok": False, "summary": "There is nothing to prepare yet."}
    if case.consent is None or not case.consent.granted:
        return {"ok": False, "summary": "I need a spoken yes before I prepare the claim."}
    if case.ticket.state == "claimable":
        case.ticket.prepare(case.consent)
    elif case.ticket.state != "ready":
        return {"ok": False, "summary": f"This ticket is {case.ticket.state}, so I cannot prepare a claim."}
    arrival = case.journey.scheduled_arrival_at + timedelta(
        minutes=int((case.delay or {}).get("delay_minutes") or 0)
    )
    deadline = claim_deadline(arrival)
    evidence = evidence_deadline(arrival) if case.fields["operator"] == "oebb" else None
    case.ticket.deadline_at = deadline
    case.ticket.evidence_deadline_at = evidence
    link = LINKS[case.fields["operator"]]
    amount = euros(case.decision.amount_cents)
    payout = payout_line(case.fields["operator"], case.payout)
    copy = (
        f"Delay compensation request\n\n"
        f"Journey: {case.journey.origin} → {case.journey.destination}\n"
        f"Train: {case.fields.get('train_number') or ' '.join(case.journey.categories)}\n"
        f"Delay at destination: {(case.delay or {}).get('delay_minutes')} minutes\n"
        f"Amount: {amount}\n"
        f"Rule: {case.decision.rule_id}\n"
        f"Source: {case.decision.source_url}\n"
        f"Deadline: {vienna_day(deadline)}\n"
        f"Payout: {payout}\n\n"
        f"Please pay delay compensation under Regulation (EU) 2021/782. "
        f"This trip was not refunded."
    )
    case.pack = {
        "copy": copy,
        "link": link,
        "deadline": deadline.isoformat(),
        "evidence_deadline": evidence.isoformat() if evidence else None,
        "amount_cents": case.decision.amount_cents,
        "rule_id": case.decision.rule_id,
        "source_url": case.decision.source_url,
        "payout": case.payout,
        "payout_line": payout,
        "payout_source": rules()[_RULESET[case.fields["operator"]]]["payout"]["source_url"],
    }
    extra = ""
    if evidence:
        extra = f" ÖBB delay confirmation closes {vienna_day(evidence)}."
    return {
        "ok": True,
        "state": case.ticket.state,
        "pack": case.pack,
        "summary": (
            f"{amount} is ready on screen. Send it yourself. "
            f"The deadline is {vienna_day(deadline)}.{extra} "
            "Paid to your bank, or as a voucher for your next ticket?"
        ),
    }


_RULESET = {"oebb": "AT", "db": "DE"}

MODE_QUESTION = "Do you want me to find money from past trips, or watch the trip you're on now?"


def mode_reply(mode: str) -> dict:
    mode = (mode or "").strip().lower()
    if mode in {"claims", "find", "find claims", "past"}:
        return {"ok": True, "mode": "claims", "summary": "Hold up a ticket from a past trip, or pick one on screen."}
    if mode in {"track", "watch", "track my trip", "now"}:
        return {
            "ok": True,
            "mode": "track",
            "summary": "Show me the ticket for the trip you're on, or tell me the train and where you're going.",
        }
    return {"ok": False, "summary": MODE_QUESTION}


def payout_line(operator: str, method: str) -> str:
    """Payout wording from the rules files (both verified 2026-12-18 on the operators' pages)."""
    if operator == "oebb":
        if method == "voucher":
            return "Request payout as ÖBB voucher (valid 10 years, usable on any ÖBB passenger services)."
        return "Paid to the payment method used for the ticket (ÖBB default)."
    if method == "voucher":
        return "Request payout as a DB voucher (DB does not state how long it is valid)."
    return "Bank transfer: enter your IBAN in DB's form yourself."


def choose_payout(book: Book, method: str) -> dict:
    case = book.active
    if method not in {"bank", "voucher"}:
        return {"ok": False, "summary": "Choose bank or voucher."}
    if case is None or case.pack is None:
        return {"ok": False, "summary": "There is no prepared claim yet."}
    case.payout = method
    line = payout_line(case.fields["operator"], method)
    case.pack["payout"] = method
    case.pack["payout_line"] = line
    case.pack["copy"] = re.sub(r"Payout: .*", f"Payout: {line}", case.pack["copy"])
    if method == "voucher" and case.fields["operator"] == "db":
        spoken = "Noted: a DB voucher. DB's form offers a voucher or a payout; it does not say how long the voucher lasts."
    elif method == "voucher":
        spoken = "Noted: an ÖBB voucher, valid for 10 years on ÖBB trains. It's in the claim pack."
    else:
        spoken = "Noted: paid as money. It's in the claim pack."
    return {"ok": True, "state": case.ticket.state, "pack": case.pack, "summary": spoken}


def choose_route(
    book: Book, choice: str, *, alternatives: dict | None, transcript: str, confirmed: bool, now: datetime
) -> dict:
    """After a delay alert: stay on, switch to an offered connection, or take a refund instead."""
    case = book.active
    if case is None or case.ticket.state != "watching":
        return {"ok": False, "summary": "There is no delayed watched train to decide on."}
    if choice == "stay":
        case.route_choice = "stay"
        if transcript.strip():
            case.consent = Consent(case.ticket.ticket_id, transcript.strip(), now, True)
        return {
            "ok": True,
            "state": "watching",
            "choice": "stay",
            "summary": "Staying on. I'll prepare the claim once the actual arrival is confirmed.",
        }
    if choice == "refund":
        if not confirmed:
            return {
                "ok": True,
                "choice": "refund",
                "needs_confirmation": True,
                "summary": "A refunded trip gets no delay compensation. Do you still want the refund instead?",
            }
        case.route_choice = "refund"
        case.fields = dict(case.fields, refunded=True)
        case.ticket.arrive()
        decision = case.ticket.assess(_facts(case, now))
        case.decision = decision
        return {
            "ok": True,
            "choice": "refund",
            "state": decision.state,
            "amount_cents": decision.amount_cents,
            "rule_id": decision.rule_id,
            "summary": "Noted: refund instead. Ask the operator for the refund; there is no delay compensation on top.",
        }
    if choice.startswith("switch"):
        options = (alternatives or {}).get("options") or []
        try:
            index = int(choice.split(":", 1)[1]) if ":" in choice else 0
            option = options[index]
        except (ValueError, IndexError):
            return {"ok": False, "summary": "That connection is not on the list. Stay on, or pick one shown."}
        case.route_choice = "switch"
        case.switched_to = option
        if transcript.strip():
            case.consent = Consent(case.ticket.ticket_id, transcript.strip(), now, True)
        return {
            "ok": True,
            "state": "watching",
            "choice": "switch",
            "summary": (
                f"Plan: {option['summary']}. Nothing is booked. {option['coverage']} "
                "I'll recheck from your actual arrival."
            ),
        }
    return {"ok": False, "summary": "Say switch, stay on, or refund."}


def list_money(book: Book) -> dict:
    rows = []
    total = 0
    for case in book.cases.values():
        if case.decision is None:
            continue
        rows.append(
            {
                "ticket_id": case.ticket.ticket_id,
                "state": case.ticket.state,
                "amount_cents": case.decision.amount_cents,
                "eligible": case.decision.eligible,
            }
        )
        if case.decision.eligible or case.ticket.state == "ready":
            total += case.decision.amount_cents
    return {
        "ok": True,
        "total_cents": total,
        "rows": rows,
        "summary": f"{euros(total)} is the total ready or owed across these tickets.",
    }


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _place(value: str) -> str:
    return _norm(value.replace("Hauptbahnhof", "Hbf").replace("hauptbahnhof", "hbf"))


def match_seed(fields: dict) -> int | None:
    """Match a read ticket to a demo seed by train number, then by route and departure time.

    Train numbers compare by digits ("RJ 61", "RJ61" and "61" match). Seeds 1 and 7 share a route,
    so a route match prefers the seed with the same departure; with no time read, the first seed wins.
    """
    train = re.sub(r"\D", "", str(fields.get("train_number") or ""))
    origin = _place(str(fields.get("origin") or ""))
    destination = _place(str(fields.get("destination") or ""))
    operator = str(fields.get("operator") or "").lower()
    departure = str(fields.get("departure_at") or "")[:16]
    by_route: int | None = None
    for number in range(1, 8):
        seed = load_seed(number)
        if operator and seed.get("operator") != operator:
            continue
        if train and re.sub(r"\D", "", str(seed.get("train_number") or "")) == train:
            return number
        same_route = (
            origin
            and destination
            and _place(str(seed.get("origin") or "")) == origin
            and _place(str(seed.get("destination") or "")) == destination
        )
        if same_route and departure and str(seed.get("departure_at") or "")[:16] == departure:
            return number
        if same_route and by_route is None:
            by_route = number
    return by_route


def _fill_from_seed(fields: dict, seed: dict) -> dict:
    merged = dict(fields)
    for key, value in seed.items():
        if key == "seed":
            continue
        current = merged.get(key)
        if current is None or current == "" or current == []:
            merged[key] = value
    # Keep the marker: a matched seed is demo data, never a real train for Apify.
    merged["seed"] = seed.get("seed")
    return merged


def record_stated_delay(book: Book, minutes: int, *, now: datetime) -> dict:
    if minutes < 0 or minutes > 24 * 60:
        return {"ok": False, "summary": "Tell me the arrival delay in minutes, up to one day."}
    return attach_delay(
        book,
        {
            "delay_minutes": minutes,
            "source": "user_evidence",
            "captured_at": now.isoformat(),
        },
    )


def remember_seed(book: Book, fields: dict) -> dict:
    matched = match_seed(fields)
    if matched is None:
        return fields
    book.seed = matched
    return _fill_from_seed(fields, seed_fields(matched))


def settle_shown_ticket(book: Book, fields: dict, *, now: datetime, reader: str) -> list[tuple[str, dict]]:
    """Read fields, attach a matched replay delay, and let the rules engine decide."""
    matched = match_seed(fields)
    if matched is None:
        book.seed = None
    fields = remember_seed(book, fields)
    steps: list[tuple[str, dict]] = [
        ("read_ticket", open_ticket(book, fields, now=now, reader=reader))
    ]
    identified = identify_journey(book, now=now)
    steps.append(("identify_journey", identified))
    if not identified.get("ok") or identified.get("state") == "watching" or matched is None:
        return steps
    steps.append(("get_delay", attach_delay(book, seed_delay(matched))))
    steps.append(("get_delay_cause", attach_cause(book, seed_cause(matched))))
    steps.append(("check_claim", assess(book, now=now)))
    return steps


def apply_seed(book: Book, number: int, *, now: datetime) -> list[tuple[str, dict]]:
    """Run the demo seed through read, delay, cause and the rules engine."""
    book.seed = number
    steps: list[tuple[str, dict]] = [
        ("read_ticket", open_ticket(book, seed_fields(number), now=now, reader="seed"))
    ]
    identified = identify_journey(book, now=now)
    steps.append(("identify_journey", identified))
    if identified.get("state") == "watching":
        return steps
    steps.append(("get_delay", attach_delay(book, seed_delay(number))))
    steps.append(("get_delay_cause", attach_cause(book, seed_cause(number))))
    steps.append(("check_claim", assess(book, now=now)))
    return steps


def seed_fields(number: int) -> dict:
    return load_seed(number)


def seed_delay(number: int) -> dict:
    return load_delay(number)


def seed_cause(number: int) -> dict:
    return load_cause(number)
