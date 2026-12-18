"""Spoken consent. The transcript stays with the record; it is not a login."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Consent:
    ticket_id: str
    transcript: str
    consented_at: datetime
    granted: bool

    def __post_init__(self) -> None:
        if self.consented_at.tzinfo is None:
            raise ValueError("consented_at must be timezone-aware UTC")
        if self.granted and not self.transcript.strip():
            raise ValueError("a granted consent needs the spoken transcript")
