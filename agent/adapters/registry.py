"""Env switches for sponsors. Unwired providers stay on their mock and say so."""

from __future__ import annotations

import json
import os
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def grok_mode() -> str:
    return os.getenv("GROK_MODE", "fake").strip().lower() or "fake"


def delay_provider() -> str:
    return os.getenv("DELAY_PROVIDER", "replay").strip().lower() or "replay"


def cause_provider() -> str:
    return os.getenv("CAUSE_PROVIDER", "mock").strip().lower() or "mock"


def load_seed(number: int) -> dict:
    path = FIXTURES / "tickets" / f"seed-{number}.expected.json"
    if not path.exists():
        raise FileNotFoundError(f"No demo seed {number}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_delay(number: int) -> dict:
    path = FIXTURES / "delays" / f"seed-{number}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    provider = delay_provider()
    data["provider_requested"] = provider
    if provider not in {"replay", "apify"}:
        data["unwired"] = provider
    return data


def load_cause(number: int) -> dict:
    path = FIXTURES / "causes" / f"seed-{number}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    provider = cause_provider()
    data["provider_requested"] = provider
    if provider != "mock":
        data["unwired"] = provider
    return data
