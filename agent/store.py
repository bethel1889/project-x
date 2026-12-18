"""JSON file storage for watches and spoken consents. No payment details are ever stored here."""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "data" / "store.json"


class Store:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or os.getenv("PROJECTX_STORE") or DEFAULT_PATH)

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def load_watches(self) -> list[dict]:
        return list(self._read().get("watches", []))

    def save_watches(self, watches: list[dict]) -> None:
        data = self._read()
        data["watches"] = watches
        self._write(data)

    def append(self, key: str, record: dict) -> None:
        """Add a consent record (e.g. browser alerts). Never pass payment details here."""
        data = self._read()
        data.setdefault(key, []).append(record)
        self._write(data)

    def records(self, key: str) -> list[dict]:
        return list(self._read().get(key, []))

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.path)
