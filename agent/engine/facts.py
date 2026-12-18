"""Inputs the rules engine is allowed to see. No model output belongs here."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TicketFacts:
    operator: str
    fare_cents: int | None
    delay_minutes: int
    categories: tuple[str, ...] = ()
    ticket_kind: str = "single"
    travel_class: int = 2
    refunded: bool = False
    cause: str | None = None
    informed_before_purchase: bool = False
    rerouted_under_60: bool = False
    missed_connection: bool = False
    through_ticket: bool = True
    delay_confirmed: bool = True
    batched_cents: int = 0


@dataclass(frozen=True)
class Decision:
    eligible: bool
    amount_cents: int
    rule_id: str
    reason: str
    source_url: str
    state: str
