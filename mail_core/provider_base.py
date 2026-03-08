"""Provider abstraction layer."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .models import MailMessage, ProviderMailbox


class MailProvider(ABC):
    """Abstract provider contract."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name."""

    @abstractmethod
    def create_mailbox(self, name_hint: str | None = None) -> ProviderMailbox:
        """Create a mailbox and return provider-issued credentials."""

    @abstractmethod
    def fetch_messages(self, jwt: str, limit: int = 20, offset: int = 0) -> list[MailMessage]:
        """Fetch mailbox messages by provider token."""

    def default_ttl_seconds(self) -> int | None:
        """Optional provider-level default TTL in seconds."""
        return None

    def is_non_expiring(self) -> bool:
        """Whether mailbox records should always be treated as non-expiring."""
        return False

    def close(self) -> None:
        """Optional cleanup hook."""
        return
