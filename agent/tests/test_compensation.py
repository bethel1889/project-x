from datetime import datetime, timezone

import pytest

from domain.consent import Consent
from domain.journey import Journey
from domain.ticket import Ticket, TransitionError
from engine.deadlines import claim_deadline, evidence_deadline, reminder_at
from engine.facts import TicketFacts
from engine.compensation import check_claim


def facts(**overrides) -> TicketFacts:
    base = dict(
        operator="db",
        fare_cents=8_990,
        delay_minutes=60,
        categories=("ICE",),
        ticket_kind="single",
        travel_class=2,
        refunded=False,
        cause=None,
        informed_before_purchase=False,
        rerouted_under_60=False,
        missed_connection=False,
        through_ticket=True,
        delay_confirmed=True,
        batched_cents=0,
    )
    base.update(overrides)
    return TicketFacts(**base)


def test_59_minutes_is_not_owed():
    decision = check_claim(facts(delay_minutes=59, fare_cents=10_000))
    assert decision.eligible is False
    assert decision.amount_cents == 0
    assert decision.state == "on_time"
    assert decision.rule_id == "EU-2021-782-UNDER-60"


def test_60_minutes_is_25_percent():
    decision = check_claim(facts(delay_minutes=60, fare_cents=5_900))
    assert decision.eligible is True
    assert decision.amount_cents == 1_475
    assert decision.rule_id == "EU-2021-782-25"
    assert decision.state == "claimable"


def test_119_minutes_stays_25_percent():
    decision = check_claim(facts(delay_minutes=119, fare_cents=5_900))
    assert decision.amount_cents == 1_475
    assert decision.rule_id == "EU-2021-782-25"


def test_120_minutes_is_50_percent():
    decision = check_claim(facts(delay_minutes=120, fare_cents=8_990))
    assert decision.eligible is True
    assert decision.amount_cents == 4_495
    assert decision.rule_id == "EU-2021-782-50"


def test_exactly_four_euros_is_paid():
    decision = check_claim(facts(delay_minutes=60, fare_cents=1_600))
    assert decision.amount_cents == 400
    assert decision.eligible is True
    assert decision.state == "claimable"


def test_just_under_four_euros_is_not_paid():
    decision = check_claim(facts(delay_minutes=60, fare_cents=1_596))
    assert decision.amount_cents == 399
    assert decision.eligible is False
    assert decision.rule_id == "EU-2021-782-MIN-4"


def test_blank_price_needs_proof():
    decision = check_claim(facts(fare_cents=None, delay_minutes=80))
    assert decision.eligible is False
    assert decision.amount_cents == 0
    assert decision.state == "needs_proof"
    assert "fare is missing" in decision.reason


def test_refunded_trip_gets_no_compensation():
    decision = check_claim(facts(refunded=True, delay_minutes=130))
    assert decision.eligible is False
    assert decision.amount_cents == 0
    assert decision.state == "refunded"


def test_force_majeure_weather_is_excluded_and_strike_is_not():
    weather = check_claim(facts(cause="weather", delay_minutes=95, fare_cents=4_000))
    strike = check_claim(facts(cause="strike", delay_minutes=95, fare_cents=4_000))
    assert weather.eligible is False
    assert weather.state == "ineligible"
    assert weather.rule_id == "EU-2021-782-FORCE-MAJEURE"
    assert strike.eligible is True
    assert strike.amount_cents == 1_000
    assert strike.state == "claimable"


def test_oebb_regional_single_is_ineligible():
    decision = check_claim(
        facts(operator="oebb", categories=("REX",), delay_minutes=70, fare_cents=1_200)
    )
    assert decision.eligible is False
    assert decision.state == "ineligible"
    assert decision.rule_id == "AT-REGIONAL"
    assert "long-distance" in decision.reason


def test_oebb_railjet_with_regional_leg_is_claimable():
    decision = check_claim(
        facts(operator="oebb", categories=("REX", "RJ"), delay_minutes=78, fare_cents=5_900)
    )
    assert decision.eligible is True
    assert decision.amount_cents == 1_475
    assert "oebb.at" in decision.source_url


def test_deutschlandticket_is_batched_below_four_euros():
    decision = check_claim(
        facts(
            ticket_kind="deutschlandticket",
            categories=("S",),
            delay_minutes=65,
            fare_cents=None,
        )
    )
    assert decision.eligible is False
    assert decision.amount_cents == 150
    assert decision.state == "below_minimum_batched"


def test_expected_delay_is_not_claimable_yet():
    decision = check_claim(facts(delay_minutes=74, delay_confirmed=False, fare_cents=5_900))
    assert decision.eligible is False
    assert decision.amount_cents == 1_475
    assert decision.state == "watching"


def test_deadlines_and_reminders():
    trip_end = datetime(2026, 1, 31, 18, 0, tzinfo=timezone.utc)
    deadline = claim_deadline(trip_end)
    assert deadline == datetime(2026, 4, 30, 18, 0, tzinfo=timezone.utc)
    assert evidence_deadline(trip_end) == datetime(2026, 2, 7, 18, 0, tzinfo=timezone.utc)
    early, late = reminder_at(deadline)
    assert early == deadline.replace(day=16)
    assert late == deadline.replace(day=27)


def test_ticket_reaches_ready_only_with_consent():
    ticket = Ticket("t1")
    ticket.watch()
    ticket.arrive()
    decision = ticket.assess(facts(delay_minutes=60, fare_cents=1_600))
    assert decision.state == "claimable"
    with pytest.raises(ValueError):
        Consent("t1", "", datetime(2026, 12, 18, tzinfo=timezone.utc), granted=True)
    with pytest.raises(TransitionError):
        ticket.prepare(
            Consent(
                "t1",
                "no",
                datetime(2026, 12, 18, tzinfo=timezone.utc),
                granted=False,
            )
        )
    ticket.prepare(
        Consent(
            "t1",
            "yes, prepare it",
            datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
            granted=True,
        )
    )
    assert ticket.state == "ready"
    ticket.hand_off()
    assert ticket.history == [
        "scheduled",
        "watching",
        "arrived",
        "claimable",
        "ready",
        "handed_off",
    ]


def test_journey_rejects_a_backwards_clock():
    start = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        Journey("oebb", "Wien Hbf", "München Hbf", ("RJ",), start, start)
