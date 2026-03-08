"""Mock provider for local testing."""

from __future__ import annotations

import random
import string

from ..models import MailMessage, ProviderMailbox, add_ttl, utc_now_iso
from ..provider_base import MailProvider


class MockProvider(MailProvider):
    def __init__(self, token_ttl_seconds: int = 3600, domain: str = "mock.local") -> None:
        self.token_ttl_seconds = int(token_ttl_seconds)
        self.domain = str(domain or "mock.local").strip().lower()
        self._messages: dict[str, list[MailMessage]] = {}

    @property
    def provider_name(self) -> str:
        return "mock"

    def default_ttl_seconds(self) -> int | None:
        return self.token_ttl_seconds

    def create_mailbox(self, name_hint: str | None = None) -> ProviderMailbox:
        local = self._sanitize_local(name_hint) if name_hint else self._random_text(8)
        if not local:
            local = self._random_text(8)
        address = f"{local}@{self.domain}"
        jwt = self._random_text(32)
        created_at = utc_now_iso()
        expires_at = add_ttl(created_at, self.token_ttl_seconds)
        self._messages.setdefault(jwt, [])
        return ProviderMailbox(jwt=jwt, address=address, created_at=created_at, expires_at=expires_at, meta={})

    def fetch_messages(self, jwt: str, limit: int = 20, offset: int = 0) -> list[MailMessage]:
        rows = self._messages.get(jwt, [])
        start = max(0, int(offset))
        end = start + max(0, int(limit))
        return list(rows[start:end])

    def push_message(self, jwt: str, raw: str, subject: str | None = None) -> None:
        if jwt not in self._messages:
            self._messages[jwt] = []
        self._messages[jwt].insert(
            0,
            MailMessage(
                raw=raw,
                subject=subject,
                received_at=utc_now_iso(),
                message_id=self._random_text(12),
            ),
        )

    def _sanitize_local(self, text: str) -> str:
        return "".join(ch for ch in str(text).lower() if ch.isalnum() or ch in "._-")[:64]

    def _random_text(self, length: int) -> str:
        pool = string.ascii_lowercase + string.digits
        return "".join(random.choice(pool) for _ in range(length))
