"""Local JSON persistence for mailbox records."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from .errors import StoreError
from .models import MailboxRecord


class JsonMailboxStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path).expanduser().resolve()
        self._lock = threading.Lock()

    def _ensure_parent(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _default_payload(self) -> dict[str, Any]:
        return {"version": 1, "mailboxes": {}}

    def _read_payload(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_payload()
        try:
            with self.path.open("r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception as exc:
            raise StoreError(f"Failed to read mailbox store '{self.path}': {exc}") from exc

        if not isinstance(payload, dict):
            raise StoreError(f"Mailbox store root must be object: {self.path}")
        if "mailboxes" not in payload or not isinstance(payload.get("mailboxes"), dict):
            payload["mailboxes"] = {}
        if "version" not in payload:
            payload["version"] = 1
        return payload

    def _write_payload(self, payload: dict[str, Any]) -> None:
        self._ensure_parent()
        tmp_path = Path(f"{self.path}.tmp")
        try:
            with tmp_path.open("w", encoding="utf-8", newline="\n") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self.path)
        except Exception as exc:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except Exception:
                pass
            raise StoreError(f"Failed to write mailbox store '{self.path}': {exc}") from exc

    def get(self, key: str) -> MailboxRecord | None:
        item_key = str(key or "").strip()
        if not item_key:
            return None
        with self._lock:
            payload = self._read_payload()
            raw = payload["mailboxes"].get(item_key)
            if not isinstance(raw, dict):
                return None
            return MailboxRecord.from_dict(raw)

    def list_records(self) -> list[MailboxRecord]:
        with self._lock:
            payload = self._read_payload()
            records: list[MailboxRecord] = []
            for raw in payload["mailboxes"].values():
                if isinstance(raw, dict):
                    records.append(MailboxRecord.from_dict(raw))
            return records

    def upsert(self, record: MailboxRecord) -> None:
        with self._lock:
            payload = self._read_payload()
            payload["mailboxes"][record.key] = record.to_dict()
            self._write_payload(payload)

    def update_fields(self, key: str, **fields: Any) -> MailboxRecord | None:
        item_key = str(key or "").strip()
        if not item_key:
            return None
        with self._lock:
            payload = self._read_payload()
            raw = payload["mailboxes"].get(item_key)
            if not isinstance(raw, dict):
                return None
            raw.update(fields)
            record = MailboxRecord.from_dict(raw)
            payload["mailboxes"][item_key] = record.to_dict()
            self._write_payload(payload)
            return record
