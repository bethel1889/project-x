"""Recompute every demo seed with the rules engine and rewrite the README demo table.

Run from the repo root:  uv run --project agent python -m agent.seed_sync
or from agent/:          uv run python seed_sync.py
A ticket in fixtures/real/seed-N.expected.json (+ optional seed-N.delay.json) replaces seed N.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cases import Book, apply_seed, euros, record_consent  # noqa: E402
from store import Store  # noqa: E402
from watcher import Clock, Watcher  # noqa: E402

ROOT = HERE.parent
README = ROOT / "README.md"
REAL = ROOT / "fixtures" / "real"
START, END = "<!-- seeds:start -->", "<!-- seeds:end -->"
# Fixed "now" so the table does not change with the clock: 18 Dec 2026, 13:00 Vienna.
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
SEEDS = range(1, 8)


class _FixedClock(Clock):
    def __init__(self, moment: datetime) -> None:
        super().__init__()
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    def jump_to(self, moment: datetime) -> None:
        self.moment = max(self.moment, moment)


def _real_override(number: int):
    """Patch the registry loaders when a real ticket stands in for this seed."""
    ticket = REAL / f"seed-{number}.expected.json"
    if not ticket.exists():
        return None
    delay = REAL / f"seed-{number}.delay.json"
    return (
        json.loads(ticket.read_text(encoding="utf-8")),
        json.loads(delay.read_text(encoding="utf-8")) if delay.exists() else None,
    )


def _watched_outcome(number: int) -> tuple[str, str]:
    """Seed 7: watch it, inject the demo +74 min, say yes, skip to arrival."""
    book = Book()
    spoken: list[str] = []

    async def say(text: str) -> None:
        spoken.append(text)

    async def emit(event: dict) -> None:
        del event

    async def run() -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            watcher = Watcher(
                book, store=Store(Path(folder) / "store.json"), clock=_FixedClock(NOW), say=say, emit=emit
            )
            apply_seed(book, number, now=NOW)
            await watcher.watch(book.active)
            await watcher.inject_delay(74)
            record_consent(book, granted=True, transcript="yes", now=NOW)
            await watcher.skip_to_arrival()

    asyncio.run(run())
    case = book.active
    assert case is not None and case.decision is not None
    amount = euros(case.decision.amount_cents) if case.decision.eligible else "nothing"
    return amount, f"Watched; with the demo +74 min it speaks up, then {case.ticket.state} at arrival ({case.decision.rule_id})"


def rows() -> list[dict]:
    import adapters.registry as registry

    table = []
    for number in SEEDS:
        override = _real_override(number)
        original = (registry.load_seed, registry.load_delay)
        if override:
            fields, delay = override
            registry.load_seed = lambda n, f=fields, k=number, o=original[0]: dict(f, seed=k) if n == k else o(n)
            if delay:
                registry.load_delay = lambda n, d=delay, k=number, o=original[1]: dict(d) if n == k else o(n)
        try:
            import cases

            cases.load_seed, cases.load_delay = registry.load_seed, registry.load_delay
            steps = apply_seed(Book(), number, now=NOW)
            fields = steps[0][1]["fields"]
            last_name, last = steps[-1]
            train = fields.get("train_number") or " ".join(fields.get("categories") or [])
            route = f"{fields['origin']} → {fields['destination']}"
            if last_name == "check_claim":
                amount = euros(last["amount_cents"]) if last["eligible"] or last["state"] == "below_minimum_batched" else "nothing"
                outcome = f"{last['state'].replace('_', ' ')} ({last['rule_id']})"
                delay = steps[2][1]["delay_minutes"]
            else:
                amount, outcome = _watched_outcome(number)
                delay = 74
            table.append(
                {
                    "seed": number,
                    "source": "real ticket" if override else "demo data",
                    "train": train,
                    "route": route,
                    "fare": euros(fields["fare_cents"]) if isinstance(fields.get("fare_cents"), int) else fields.get("ticket_kind"),
                    "delay": delay,
                    "amount": amount,
                    "outcome": outcome,
                }
            )
        finally:
            registry.load_seed, registry.load_delay = original
            import cases

            cases.load_seed, cases.load_delay = original
    return table


def render(table: list[dict]) -> str:
    lines = [
        "| Seed | Ticket | Fare | Delay (min) | Owed | Rules engine outcome |",
        "|---|---|---|---|---|---|",
    ]
    for row in table:
        lines.append(
            f"| {row['seed']} ({row['source']}) | {row['train']}, {row['route']} | {row['fare']} | "
            f"{row['delay']} | {row['amount']} | {row['outcome']} |"
        )
    return "\n".join(lines)


def block(table: list[dict]) -> str:
    return f"{START}\n{render(table)}\n{END}"


def current_block(text: str) -> str:
    start = text.index(START)
    end = text.index(END) + len(END)
    return text[start:end]


def main() -> None:
    text = README.read_text(encoding="utf-8")
    new = text.replace(current_block(text), block(rows()))
    README.write_text(new, encoding="utf-8")
    print("README demo table updated.")


if __name__ == "__main__":
    main()
