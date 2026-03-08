"""Custom exceptions for the mail service module."""


class MailCoreError(Exception):
    """Base exception for all mail_core errors."""


class ConfigError(MailCoreError):
    """Raised when mail configuration is invalid."""


class ProviderNotFoundError(ConfigError):
    """Raised when a provider type is not registered."""


class StoreError(MailCoreError):
    """Raised when local persistence fails."""


class MailboxNotFoundError(MailCoreError):
    """Raised when a mailbox key cannot be found."""


class ProviderError(MailCoreError):
    """Base exception for provider runtime failures."""


class ProviderRequestError(ProviderError):
    """Raised for network/request/response errors from provider."""


class ProviderAuthError(ProviderError):
    """Raised when provider token/authentication is invalid."""
