"""Ticket state machine. Money decisions come from the rules engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from domain.consent import Consent
from engine.facts import Decision, TicketFacts
from engine.compensation import check_claim


class TransitionError(ValueError):
    pass


_ASSESSED = {
    "on_time",
    "claimable",
    "ineligible",
    "needs_proof",
    "refunded",
    "below_minimum_batched",
}


@dataclass
class Ticket:
    ticket_id: str
    state: str = "scheduled"
    decision: Decision | None = None
    consent: Consent | None = None
    deadline_at: datetime | None = None
    evidence_deadline_at: datetime | None = None
    history: list[str] = field(default_factory=lambda: ["scheduled"])

    def watch(self) -> None:
        self._move("scheduled", "watching")

    def arrive(self) -> None:
        if self.state not in {"scheduled", "watching"}:
            raise TransitionError(f"cannot arrive from {self.state}")
        self._set("arrived")

    def assess(self, facts: TicketFacts) -> Decision:
        if self.state != "arrived":
            raise TransitionError("assess only after the trip is marked arrived")
        decision = check_claim(facts)
        if decision.state not in _ASSESSED:
            raise TransitionError(f"unexpected assessment state {decision.state}")
        self.decision = decision
        self._set(decision.state)
        return decision

    def prepare(self, consent: Consent) -> None:
        if self.state != "claimable":
            raise TransitionError("a claim can be prepared only from claimable")
        if not consent.granted:
            raise TransitionError("spoken consent is required before the claim is prepared")
        if consent.ticket_id != self.ticket_id:
            raise TransitionError("consent is for a different ticket")
        self.consent = consent
        self._set("ready")

    def hand_off(self) -> None:
        self._move("ready", "handed_off")

    def expire(self) -> None:
        if self.state in {"handed_off", "expired"}:
            raise TransitionError(f"cannot expire from {self.state}")
        self._set("expired")

    def _move(self, expected: str, target: str) -> None:
        if self.state != expected:
            raise TransitionError(f"cannot go from {self.state} to {target}")
        self._set(target)

    def _set(self, target: str) -> None:
        self.state = target
        self.history.append(target)
