import asyncio
import json
from datetime import datetime, timezone

from tools import make_tools

from adapters.grok_real import parse_ticket_json, response_text
from cases import (
    Book,
    apply_seed,
    assess,
    attach_cause,
    attach_delay,
    identify_journey,
    open_ticket,
    prepare_claim,
    record_consent,
    record_stated_delay,
    seed_cause,
    settle_shown_ticket,
    seed_delay,
    seed_fields,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def run_seed(number: int, now: datetime = NOW) -> dict:
    book = Book()
    book.seed = number
    opened = open_ticket(book, seed_fields(number), now=now, reader="seed")
    assert opened["ok"] is True
    identified = identify_journey(book, now=now)
    assert identified["ok"] is True
    delayed = attach_delay(book, seed_delay(number))
    assert delayed["source"] == "replayed"
    assert delayed["label"].startswith("Demo data, captured ")
    assert "real" not in delayed["label"].lower()
    caused = attach_cause(book, seed_cause(number))
    assert caused["ok"] is True
    return assess(book, now=now) | {"book": book}


def test_apply_seed_one_reaches_the_engine():
    steps = apply_seed(Book(), 1, now=NOW)
    decision = steps[-1][1]
    assert decision["amount_cents"] == 1_475
    assert decision["summary"].startswith("€14.75")


def test_seed_one_is_prepared_only_after_yes():
    result = run_seed(1)
    book = result["book"]
    assert result["eligible"] is True
    assert result["amount_cents"] == 1_475
    assert result["summary"].startswith("€14.75")
    refused = prepare_claim(book, now=NOW)
    assert refused["ok"] is False
    record_consent(book, granted=True, transcript="yes, prepare it", now=NOW)
    ready = prepare_claim(book, now=NOW)
    assert ready["state"] == "ready"
    assert "oebb.at" in ready["pack"]["link"]
    assert "sent" not in ready["summary"].lower()


def test_seed_two_is_half_the_fare():
    result = run_seed(2)
    assert result["amount_cents"] == 4_495
    assert result["eligible"] is True


def test_seed_three_on_time_owes_nothing():
    result = run_seed(3)
    assert result["eligible"] is False
    assert result["state"] == "on_time"


def test_seed_four_regional_explains_why():
    result = run_seed(4)
    assert result["eligible"] is False
    assert result["rule_id"] == "AT-REGIONAL"
    assert "long-distance" in result["summary"]


def test_seed_five_weather_is_excluded():
    result = run_seed(5)
    assert result["eligible"] is False
    assert result["rule_id"] == "EU-2021-782-FORCE-MAJEURE"


def test_seed_six_is_batched_under_four_euros():
    result = run_seed(6)
    assert result["state"] == "below_minimum_batched"
    assert result["amount_cents"] == 150


def test_seed_seven_is_not_claimable_before_departure():
    result = run_seed(7)
    assert result["state"] == "watching"
    assert "not arrived" in result["summary"]


def test_grok_json_is_parsed_without_inventing_a_delay():
    raw = response_text(
        {
            "output": [
                {
                    "content": [
                        {
                            "type": "output_text",
                            "text": '{"operator":"oebb","origin":"Wien Hbf","categories":["rj"],"fare_cents":5900}',
                        }
                    ]
                }
            ]
        }
    )
    parsed = parse_ticket_json(raw)
    assert parsed["operator"] == "oebb"
    assert parsed["categories"] == ["RJ"]
    assert "delay_minutes" not in parsed


def test_yes_prepares_the_claim_through_the_voice_tools(monkeypatch):
    class _Job:
        room = None

    async def _publish(room, event):
        del room, event

    monkeypatch.setattr("tools.get_job_context", lambda: _Job())
    monkeypatch.setattr("tools.publish", _publish)
    book = Book()
    apply_seed(book, 1, now=NOW)
    tools = {tool.id: tool for tool in make_tools(book)}

    async def run():
        refused = json.loads(await tools["prepare_claim"](None))
        consent = json.loads(await tools["record_consent"](None, True, "yes, prepare it"))
        ready = json.loads(await tools["prepare_claim"](None))
        totals = json.loads(await tools["list_money"](None))
        return refused, consent, ready, totals

    refused, consent, ready, totals = asyncio.run(run())
    assert refused["ok"] is False
    assert consent["ok"] is True
    assert ready["state"] == "ready"
    assert totals["ok"] is True


def test_shown_seed_ticket_is_priced_by_the_engine():
    fields = {
        "operator": "oebb",
        "origin": "Wien Hauptbahnhof",
        "destination": "München Hauptbahnhof",
        "categories": ["RJ"],
        "train_number": "RJ61",
        "fare_cents": None,
        "departure_at": None,
        "scheduled_arrival_at": None,
    }
    steps = settle_shown_ticket(Book(), fields, now=NOW, reader="grok")
    assert steps[-1][0] == "check_claim"
    assert steps[-1][1]["amount_cents"] == 1_475
    assert steps[-1][1]["summary"].startswith("€14.75")


def test_shown_seed_one_is_not_mistaken_for_seed_seven():
    # Found in a live call: Grok read "61" and the route-only match picked seed 7 (same route).
    from cases import match_seed

    base = {"operator": "oebb", "origin": "Wien Hbf", "destination": "München Hbf", "categories": ["RJ"]}
    assert match_seed(dict(base, train_number="61")) == 1
    assert match_seed(dict(base, train_number=None, departure_at="2026-12-17T08:10:00+01:00")) == 1
    assert match_seed(dict(base, train_number=None, departure_at="2026-12-18T20:30:00+01:00")) == 7
    assert match_seed(dict(base, train_number=None)) == 1


def test_shown_ticket_uses_the_engine_for_a_stated_delay():
    book = Book()
    fields = {
        "operator": "db",
        "origin": "Hamburg Hbf",
        "destination": "Frankfurt Hbf",
        "categories": ["ICE"],
        "train_number": "ICE 999",
        "fare_cents": 10_000,
        "ticket_kind": "single",
        "travel_class": 2,
        "departure_at": "2026-12-17T08:00:00+01:00",
        "scheduled_arrival_at": "2026-12-17T12:00:00+01:00",
        "refunded": False,
    }
    steps = settle_shown_ticket(book, fields, now=NOW, reader="grok")
    assert steps[-1][0] == "identify_journey"
    stated = record_stated_delay(book, 130, now=NOW)
    assert stated["source"] == "user_evidence"
    assert stated["label"].startswith("From you, captured ")
    attach_cause(book, {"cause": None, "source": "none", "summary": "No disruption notice is on file."})
    decision = assess(book, now=NOW)
    assert decision["eligible"] is True
    assert decision["amount_cents"] == 5_000


def test_missing_ticket_times_do_not_crash():
    book = Book()
    open_ticket(
        book,
        {"operator": "oebb", "origin": "Linz", "destination": "Graz", "categories": ["RJ"]},
        now=NOW,
        reader="grok",
    )
    result = identify_journey(book, now=NOW)
    assert result["ok"] is False
    assert "arrival time" in result["summary"]


def test_check_claim_can_be_repeated():
    result = run_seed(1)
    again = assess(result["book"], now=NOW)
    assert again["amount_cents"] == 1_475
