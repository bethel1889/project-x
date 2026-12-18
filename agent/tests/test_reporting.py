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
    seed_cause,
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
    assert delayed["label"].startswith("Replay of real data, captured ")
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
