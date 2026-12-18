"""A journey identified from ticket fields. It does not look up a timetable."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Journey:
    operator: str
    origin: str
    destination: str
    categories: tuple[str, ...]
    departure_at: datetime
    scheduled_arrival_at: datetime

    def __post_init__(self) -> None:
        if self.operator not in {"oebb", "db"}:
            raise ValueError(f"unsupported operator {self.operator}")
        if self.scheduled_arrival_at <= self.departure_at:
            raise ValueError("arrival must be after departure")

    @property
    def long_distance(self) -> bool:
        long_distance = {"RJ", "RJX", "IC", "EC", "ICE", "D", "NJ", "EN"}
        return any(category.upper() in long_distance for category in self.categories)
