"""Pure compensation decisions. Callers pass facts; this module does not call a model."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from engine.facts import Decision, TicketFacts

_RULES = Path(__file__).parent / "rules"


@lru_cache(maxsize=1)
def rules() -> dict[str, dict]:
    loaded = {}
    for name in ("EU", "DE", "AT"):
        loaded[name] = json.loads((_RULES / f"{name}.json").read_text(encoding="utf-8"))
    return loaded


def _decision(
    *,
    eligible: bool,
    amount_cents: int,
    rule_id: str,
    reason: str,
    source_url: str,
    state: str,
) -> Decision:
    return Decision(
        eligible=eligible,
        amount_cents=amount_cents,
        rule_id=rule_id,
        reason=reason,
        source_url=source_url,
        state=state,
    )


def _percent_of(fare_cents: int, percent: int) -> int:
    return fare_cents * percent // 100


def _band(eu: dict, delay_minutes: int) -> dict | None:
    for band in eu["bands"]:
        if delay_minutes >= band["min_minutes"]:
            return band
    return None


def check_claim(facts: TicketFacts) -> Decision:
    """Return eligibility, cents, rule id, reason and source. Never guesses a missing fare."""
    eu = rules()["EU"]
    de = rules()["DE"]
    at = rules()["AT"]
    operator = facts.operator.lower()
    source = at["source_url"] if operator == "oebb" else (
        de["source_url"] if operator == "db" else eu["source_url"]
    )
    cause = (facts.cause or "").lower()
    categories = tuple(part.upper() for part in facts.categories)
    kind = facts.ticket_kind.lower()

    if facts.refunded:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-REFUND",
            reason="A refunded trip does not also get delay compensation.",
            source_url=eu["source_url"],
            state="refunded",
        )

    if operator == "oebb" and kind in at["out_of_scope"]:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="AT-KLIMATICKET",
            reason="Klimaticket and annual passes are out of scope for this claim.",
            source_url=at["source_url"],
            state="ineligible",
        )

    if operator == "oebb" and categories and set(categories) <= set(at["regional"]):
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="AT-REGIONAL",
            reason=(
                "This is an ÖBB regional single ticket. Compensation needs at least one "
                "long-distance train (RJ, RJX, IC, EC, ICE, D, NJ or EN)."
            ),
            source_url=at["source_url"],
            state="ineligible",
        )

    excluded = [mode for mode in de["excluded_modes"] if mode.upper() in categories]
    if operator == "db" and excluded:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="DE-NOT-RAIL",
            reason=f"{excluded[0]} is outside DB passenger-rights compensation.",
            source_url=de["source_url"],
            state="ineligible",
        )

    if facts.informed_before_purchase:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-BEFORE-PURCHASE",
            reason="No compensation when the delay was announced before the ticket was bought.",
            source_url=eu["source_url"],
            state="ineligible",
        )

    if facts.missed_connection and not facts.through_ticket:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-THROUGH",
            reason="A missed connection is protected only on a through-ticket.",
            source_url=eu["source_url"],
            state="ineligible",
        )

    if facts.rerouted_under_60:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-REROUTE",
            reason="Rerouting that brings the delay under 60 minutes pays nothing.",
            source_url=eu["source_url"],
            state="ineligible",
        )

    if cause in eu["force_majeure_causes"]:
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-FORCE-MAJEURE",
            reason=f"This delay is excluded as force majeure ({cause.replace('_', ' ')}). A staff strike is not.",
            source_url=eu["source_url"],
            state="ineligible",
        )

    if facts.delay_minutes < 60 and (facts.delay_confirmed or facts.delay_minutes < eu["heads_up_minutes"]):
        return _decision(
            eligible=False,
            amount_cents=0,
            rule_id="EU-2021-782-UNDER-60",
            reason=f"Arrival delay is {facts.delay_minutes} minutes. Compensation starts at 60.",
            source_url=source,
            state="on_time" if facts.delay_confirmed else "watching",
        )

    season = de["season"].get(kind) if operator == "db" else None
    if season is not None:
        amount = season["class_1_cents"] if facts.travel_class == 1 else season["class_2_cents"]
        rule_id = season["rule_id"]
        percent = None
    else:
        if facts.fare_cents is None:
            return _decision(
                eligible=False,
                amount_cents=0,
                rule_id="EU-2021-782-MISSING-FARE",
                reason="The fare is missing, so the amount cannot be calculated.",
                source_url=source,
                state="needs_proof",
            )
        if facts.fare_cents < 0:
            raise ValueError("fare_cents cannot be negative")
        band = _band(eu, max(facts.delay_minutes, 60))
        assert band is not None
        percent = band["percent"]
        amount = _percent_of(facts.fare_cents, percent)
        rule_id = band["rule_id"]

    if not facts.delay_confirmed:
        preview = f"€{amount / 100:.2f}"
        return _decision(
            eligible=False,
            amount_cents=amount,
            rule_id="EU-2021-782-EXPECTED",
            reason=(
                f"Expected delay is {facts.delay_minutes} minutes, likely about {preview}. "
                "The claim waits until the actual arrival is confirmed."
            ),
            source_url=source,
            state="watching",
        )

    minimum = eu["minimum_payout_cents"]
    payable = amount + facts.batched_cents
    if amount < minimum and payable < minimum:
        if season is not None:
            return _decision(
                eligible=False,
                amount_cents=amount,
                rule_id=rule_id,
                reason=(
                    f"This delay is €{amount / 100:.2f}. "
                    f"It is filed once the batched total reaches €{minimum / 100:.0f}."
                ),
                source_url=de["source_url"],
                state="below_minimum_batched",
            )
        return _decision(
            eligible=False,
            amount_cents=amount,
            rule_id="EU-2021-782-MIN-4",
            reason=f"€{amount / 100:.2f} is under the €4 minimum, so it is not paid.",
            source_url=source,
            state="ineligible",
        )

    if percent == 50:
        share = "50%"
    elif percent == 25:
        share = "25%"
    else:
        share = "the flat season-ticket rate"
    return _decision(
        eligible=True,
        amount_cents=amount if amount >= minimum else payable,
        rule_id=rule_id,
        reason=f"€{amount / 100:.2f} is owed ({share}) for a {facts.delay_minutes} minute delay.",
        source_url=source,
        state="claimable",
    )
