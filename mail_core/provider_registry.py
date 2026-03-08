"""Provider registry and runtime factory."""

from __future__ import annotations

from collections.abc import Callable

from .errors import ProviderNotFoundError
from .models import ProviderConfig
from .provider_base import MailProvider
from .providers.cloudflare_worker import CloudflareWorkerProvider
from .providers.duckmail_provider import DuckMailProvider
from .providers.gptmail_provider import GPTMailProvider
from .providers.mock_provider import MockProvider

ProviderFactory = Callable[[ProviderConfig], MailProvider]


class ProviderRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, ProviderFactory] = {}

    def register(self, provider_type: str, factory: ProviderFactory) -> None:
        key = str(provider_type or "").strip().lower()
        if not key:
            raise ValueError("provider_type cannot be empty.")
        self._factories[key] = factory

    def create(self, provider_config: ProviderConfig) -> MailProvider:
        provider_type = str(provider_config.type or "").strip().lower()
        factory = self._factories.get(provider_type)
        if factory is None:
            known = ", ".join(sorted(self._factories.keys())) or "<none>"
            raise ProviderNotFoundError(
                f"Provider type '{provider_type}' is not registered. Known types: {known}"
            )
        return factory(provider_config)


def _build_cloudflare_worker(config: ProviderConfig) -> MailProvider:
    return CloudflareWorkerProvider(**config.options)


def _build_mock(config: ProviderConfig) -> MailProvider:
    return MockProvider(**config.options)


def _build_duckmail(config: ProviderConfig) -> MailProvider:
    return DuckMailProvider(**config.options)


def _build_gptmail(config: ProviderConfig) -> MailProvider:
    return GPTMailProvider(**config.options)


def create_default_registry() -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register("cloudflare_worker", _build_cloudflare_worker)
    registry.register("mock", _build_mock)
    registry.register("duckmail", _build_duckmail)
    registry.register("gpt_mail", _build_gptmail)
    return registry
