"""Data models shared by API, store, and providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso(timespec: str = "milliseconds") -> str:
    return utc_now().isoformat(timespec=timespec).replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except Exception:
        return None


def add_ttl(created_at: str, ttl_seconds: int) -> str:
    created_dt = parse_iso_datetime(created_at) or utc_now()
    expires_at = created_dt + timedelta(seconds=int(ttl_seconds))
    return expires_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(slots=True)
class ProviderConfig:
    id: str
    type: str
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MailConfig:
    default_provider_id: str
    store_path: str
    providers: dict[str, ProviderConfig] = field(default_factory=dict)
    base_dir: str = ""


@dataclass(slots=True)
class ProviderMailbox:
    jwt: str
    address: str
    created_at: str
    expires_at: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MailMessage:
    raw: str
    subject: str | None = None
    from_addr: str | None = None
    to_addr: str | None = None
    received_at: str | None = None
    message_id: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MailboxRecord:
    key: str
    provider_id: str
    address: str
    jwt: str
    created_at: str
    expires_at: str | None
    updated_at: str
    rotation_count: int = 0
    last_fetch_at: str | None = None
    last_error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MailboxRecord":
        return cls(
            key=str(data.get("key") or ""),
            provider_id=str(data.get("provider_id") or ""),
            address=str(data.get("address") or ""),
            jwt=str(data.get("jwt") or ""),
            created_at=str(data.get("created_at") or ""),
            expires_at=data.get("expires_at"),
            updated_at=str(data.get("updated_at") or ""),
            rotation_count=int(data.get("rotation_count") or 0),
            last_fetch_at=data.get("last_fetch_at"),
            last_error=data.get("last_error"),
            meta=data.get("meta") if isinstance(data.get("meta"), dict) else {},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "provider_id": self.provider_id,
            "address": self.address,
            "jwt": self.jwt,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "updated_at": self.updated_at,
            "rotation_count": self.rotation_count,
            "last_fetch_at": self.last_fetch_at,
            "last_error": self.last_error,
            "meta": self.meta,
        }
