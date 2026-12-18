"""Ticket reading through the xAI responses API. Docs: https://docs.x.ai/docs/guides/image-understanding"""

from __future__ import annotations

import base64
import json
import os
import re

_PROMPT = """Read this rail ticket and return one JSON object only, with these keys:
operator ("oebb" or "db"), origin, destination, categories (train types such as RJ, RJX, ICE, IC, EC, REX, S),
train_number, fare_cents (integer cents, or null), ticket_kind ("single", "deutschlandticket", "bahncard100", or "klimaticket"),
travel_class (1 or 2), departure_at (ISO 8601), scheduled_arrival_at (ISO 8601).
Use null for anything you cannot see. Do not invent a delay, a cause, or a price."""


def response_text(payload: dict) -> str:
    texts: list[str] = []
    for item in payload.get("output") or []:
        for part in item.get("content") or []:
            text = part.get("text")
            if text and part.get("type") in {None, "output_text", "text"}:
                texts.append(text)
    if not texts and isinstance(payload.get("output_text"), str):
        texts.append(payload["output_text"])
    if not texts:
        raise ValueError("Grok returned no text")
    return "\n".join(texts)


def parse_ticket_json(raw: str) -> dict:
    cleaned = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("Grok ticket JSON must be an object")
    operator = str(data.get("operator") or "").lower()
    if operator not in {"oebb", "db"}:
        raise ValueError("Grok did not return operator oebb or db")
    data["operator"] = operator
    categories = data.get("categories") or []
    if isinstance(categories, str):
        categories = [categories]
    data["categories"] = [str(item).upper() for item in categories]
    if data.get("fare_cents") is not None:
        data["fare_cents"] = int(data["fare_cents"])
    return data


def _base_url() -> str:
    base = os.environ.get("XAI_BASE_URL", "https://api.grok.com").rstrip("/")
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    return base


def read_ticket_image(image: bytes, mime: str = "image/jpeg") -> dict:
    if not image:
        raise ValueError("No ticket photo to read")
    api_key = os.environ.get("XAI_API_KEY")
    if not api_key:
        raise ValueError("XAI_API_KEY is not set")
    from openai import OpenAI

    encoded = base64.b64encode(image).decode("ascii")
    client = OpenAI(api_key=api_key, base_url=_base_url(), timeout=40.0)
    response = client.responses.create(
        model=os.environ.get("XAI_MODEL") or "grok-4.7",
        input=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_image",
                        "image_url": f"data:{mime};base64,{encoded}",
                        "detail": "high",
                    },
                    {"type": "input_text", "text": _PROMPT},
                ],
            }
        ],
    )
    payload = response.model_dump()
    return parse_ticket_json(response_text(payload))
