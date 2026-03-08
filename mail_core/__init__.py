"""Public exports for mail_core."""

from .api import MailService
from .config import load_mail_config
from .errors import (
    ConfigError,
    MailCoreError,
    MailboxNotFoundError,
    ProviderAuthError,
    ProviderError,
    ProviderNotFoundError,
    ProviderRequestError,
    StoreError,
)
from .models import MailMessage, MailboxRecord

__all__ = [
    "MailService",
    "MailMessage",
    "MailboxRecord",
    "load_mail_config",
    "MailCoreError",
    "ConfigError",
    "StoreError",
    "ProviderError",
    "ProviderRequestError",
    "ProviderAuthError",
    "ProviderNotFoundError",
    "MailboxNotFoundError",
]
