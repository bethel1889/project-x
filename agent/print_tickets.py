"""Write printable demo tickets (SVG) from fixtures/tickets/seed-N.expected.json.

Run: uv run python print_tickets.py   (open the SVGs in a browser and print at 100%)
The fields come only from the .expected.json files, so the printed ticket and the fixture agree.
Every ticket says it is a demo fixture and not valid for travel; no operator logos are used.
"""

from __future__ import annotations

import json
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

TICKETS = Path(__file__).resolve().parents[1] / "fixtures" / "tickets"
VIENNA = ZoneInfo("Europe/Vienna")
OPERATORS = {"oebb": "ÖBB", "db": "Deutsche Bahn"}
KINDS = {"single": "Single ticket", "deutschlandticket": "Deutschlandticket"}


def _time(value: str | None) -> tuple[str, str]:
    if not value:
        return "", ""
    moment = datetime.fromisoformat(value).astimezone(VIENNA)
    return moment.strftime("%d.%m.%Y"), moment.strftime("%H:%M")


def render(fields: dict) -> str:
    day, departs = _time(fields.get("departure_at"))
    _, arrives = _time(fields.get("scheduled_arrival_at"))
    fare = fields.get("fare_cents")
    fare_text = f"EUR {fare / 100:.2f}".replace(".", ",") if isinstance(fare, int) else "Season ticket"
    operator = OPERATORS.get(fields["operator"], fields["operator"])
    kind = KINDS.get(fields.get("ticket_kind") or "single", str(fields.get("ticket_kind")))
    rows = [
        (40, 70, 34, "bold", operator),
        (40, 108, 20, "normal", f"{kind}   {fields.get('travel_class', 2)}. Klasse / class"),
        (40, 175, 40, "bold", f"{fields['origin']}  →  {fields['destination']}"),
        (40, 230, 26, "normal", f"Date {day}"),
        (40, 270, 26, "normal", f"Departs {departs}    Arrives {arrives}"),
        (40, 310, 26, "normal", f"Train {fields.get('train_number') or ' '.join(fields.get('categories') or [])}"),
        (40, 370, 34, "bold", f"Price {fare_text}"),
        (40, 440, 16, "normal", f"DEMO TICKET, seed {fields['seed']}. Project X test fixture. Not valid for travel."),
    ]
    text = "\n".join(
        f'  <text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}">{escape(value)}</text>'
        for x, y, size, weight, value in rows
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="480" viewBox="0 0 900 480">\n'
        '  <rect x="4" y="4" width="892" height="472" rx="12" fill="#ffffff" stroke="#111111" stroke-width="4"/>\n'
        '  <g font-family="Consolas, Menlo, monospace" fill="#111111">\n'
        f"{text}\n"
        "  </g>\n"
        "</svg>\n"
    )


def main() -> None:
    for path in sorted(TICKETS.glob("seed-*.expected.json")):
        fields = json.loads(path.read_text(encoding="utf-8"))
        target = path.with_name(path.name.replace(".expected.json", ".svg"))
        target.write_text(render(fields), encoding="utf-8")
        print(f"wrote {target.name}")


if __name__ == "__main__":
    main()
