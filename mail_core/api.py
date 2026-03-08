"""Unified MailService API for callers."""

from __future__ import annotations

import threading
import time
from typing import Any

from .code_parser import extract_verification_code
from .config import load_mail_config
from .errors import MailboxNotFoundError, ProviderAuthError, ProviderError
from .models import MailConfig, MailMessage, MailboxRecord, ProviderMailbox, add_ttl, parse_iso_datetime, utc_now, utc_now_iso
from .provider_base import MailProvider
from .provider_registry import ProviderRegistry, create_default_registry
from .store import JsonMailboxStore


class MailService:
    """Facade used by application code."""

    def __init__(
        self,
        config: MailConfig,
        store: JsonMailboxStore,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self._config = config
        self._store = store
        self._registry = registry or create_default_registry()
        self._provider_cache: dict[str, MailProvider] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, config_path: str) -> "MailService":
        config = load_mail_config(config_path)
        store = JsonMailboxStore(config.store_path)
        return cls(config=config, store=store)

    def list_mailboxes(self) -> list[MailboxRecord]:
        return self._store.list_records()

    def acquire_mailbox(
        self,
        key: str,
        provider_id: str | None = None,
        name_hint: str | None = None,
        force_recreate: bool = False,
    ) -> MailboxRecord:
        mailbox_key = str(key or "").strip()
        if not mailbox_key:
            raise ValueError("key cannot be empty")

        with self._lock:
            existing = self._store.get(mailbox_key)
            target_provider_id = self._resolve_provider_id(provider_id, existing)

            if (
                existing
                and not force_recreate
                and existing.provider_id == target_provider_id
                and not self._is_expired(existing)
            ):
                return existing

            return self._create_or_rotate(
                key=mailbox_key,
                provider_id=target_provider_id,
                name_hint=name_hint,
                previous=existing,
                reason="force_recreate" if force_recreate else "expired_or_missing",
            )

    def refresh_if_expired(
        self,
        key: str,
        provider_id: str | None = None,
        name_hint: str | None = None,
        create_if_missing: bool = True,
    ) -> MailboxRecord:
        mailbox_key = str(key or "").strip()
        if not mailbox_key:
            raise ValueError("key cannot be empty")

        with self._lock:
            existing = self._store.get(mailbox_key)
            if not existing:
                if not create_if_missing:
                    raise MailboxNotFoundError(f"Mailbox key not found: {mailbox_key}")
                target_provider_id = self._resolve_provider_id(provider_id, None)
                return self._create_or_rotate(
                    key=mailbox_key,
                    provider_id=target_provider_id,
                    name_hint=name_hint,
                    previous=None,
                    reason="missing",
                )

            if not self._is_expired(existing):
                return existing

            return self._create_or_rotate(
                key=mailbox_key,
                provider_id=existing.provider_id,
                name_hint=name_hint,
                previous=existing,
                reason="expired",
            )

    def get_messages(
        self,
        key: str,
        limit: int = 20,
        offset: int = 0,
        provider_id: str | None = None,
        name_hint: str | None = None,
        create_if_missing: bool = True,
    ) -> tuple[MailboxRecord, list[MailMessage]]:
        record = self.refresh_if_expired(
            key=key,
            provider_id=provider_id,
            name_hint=name_hint,
            create_if_missing=create_if_missing,
        )

        provider = self._get_provider(record.provider_id)
        try:
            messages = provider.fetch_messages(jwt=record.jwt, limit=limit, offset=offset)
        except ProviderAuthError:
            # Token may be revoked even before recorded expiry; rotate once and retry.
            with self._lock:
                latest = self._store.get(record.key) or record
                rotated = self._create_or_rotate(
                    key=record.key,
                    provider_id=latest.provider_id,
                    name_hint=name_hint,
                    previous=latest,
                    reason="auth_error",
                )
            provider = self._get_provider(rotated.provider_id)
            messages = provider.fetch_messages(jwt=rotated.jwt, limit=limit, offset=offset)
            record = rotated
        except ProviderError as exc:
            self._store.update_fields(record.key, last_error=str(exc), updated_at=utc_now_iso())
            raise

        now_iso = utc_now_iso()
        self._store.update_fields(record.key, last_fetch_at=now_iso, last_error=None, updated_at=now_iso)
        refreshed = self._store.get(record.key) or record
        return refreshed, messages

    def get_latest_raw(
        self,
        key: str,
        provider_id: str | None = None,
        name_hint: str | None = None,
        create_if_missing: bool = True,
    ) -> tuple[MailboxRecord, str | None]:
        record, messages = self.get_messages(
            key=key,
            limit=1,
            offset=0,
            provider_id=provider_id,
            name_hint=name_hint,
            create_if_missing=create_if_missing,
        )
        if not messages:
            return record, None
        return record, messages[0].raw

    def get_verification_code(
        self,
        key: str,
        timeout_sec: int = 180,
        poll_interval_sec: int = 5,
        provider_id: str | None = None,
        name_hint: str | None = None,
        create_if_missing: bool = True,
        limit: int = 20,
    ) -> tuple[MailboxRecord, str | None]:
        started_at = time.monotonic()
        seen_fingerprints: set[str] = set()
        current_record: MailboxRecord | None = None

        while time.monotonic() - started_at < timeout_sec:
            record, messages = self.get_messages(
                key=key,
                limit=limit,
                offset=0,
                provider_id=provider_id,
                name_hint=name_hint,
                create_if_missing=create_if_missing,
            )
            current_record = record
            for msg in messages:
                fingerprint = self._message_fingerprint(msg)
                if fingerprint in seen_fingerprints:
                    continue
                seen_fingerprints.add(fingerprint)
                code = extract_verification_code(msg.raw or "")
                if code:
                    return record, code
            time.sleep(max(1, int(poll_interval_sec)))
        return current_record or self.refresh_if_expired(
            key=key,
            provider_id=provider_id,
            name_hint=name_hint,
            create_if_missing=create_if_missing,
        ), None

    def close(self) -> None:
        for provider in self._provider_cache.values():
            try:
                provider.close()
            except Exception:
                pass
        self._provider_cache.clear()

    def _message_fingerprint(self, message: MailMessage) -> str:
        msg_id = str(message.message_id or "").strip()
        if msg_id:
            return msg_id
        body = str(message.raw or "")
        return str(hash(body))

    def _resolve_provider_id(self, preferred: str | None, existing: MailboxRecord | None) -> str:
        if preferred and preferred.strip():
            return preferred.strip()
        if existing and existing.provider_id.strip():
            return existing.provider_id
        return self._config.default_provider_id

    def _get_provider(self, provider_id: str) -> MailProvider:
        pid = str(provider_id or "").strip()
        if not pid:
            raise ValueError("provider_id cannot be empty")

        provider = self._provider_cache.get(pid)
        if provider is not None:
            return provider

        config = self._config.providers.get(pid)
        if config is None:
            known = ", ".join(self._config.providers.keys())
            raise ValueError(f"provider_id '{pid}' not in config providers: {known}")
        provider = self._registry.create(config)
        self._provider_cache[pid] = provider
        return provider

    def _is_expired(self, record: MailboxRecord) -> bool:
        provider = self._get_provider(record.provider_id)
        if provider.is_non_expiring():
            return False
        if not record.expires_at:
            return False
        expires_dt = parse_iso_datetime(record.expires_at)
        if expires_dt is None:
            return True
        return expires_dt <= utc_now()

    def _resolve_expires_at(
        self,
        provider_id: str,
        provider_mailbox: ProviderMailbox,
        created_at: str,
    ) -> str | None:
        if provider_mailbox.expires_at:
            return provider_mailbox.expires_at

        provider_cfg = self._config.providers.get(provider_id)
        ttl_from_cfg = None
        if provider_cfg:
            ttl_raw = provider_cfg.options.get("token_ttl_seconds")
            if ttl_raw is not None and str(ttl_raw).strip():
                try:
                    ttl_from_cfg = int(ttl_raw)
                except Exception:
                    ttl_from_cfg = None
        if ttl_from_cfg and ttl_from_cfg > 0:
            return add_ttl(created_at, ttl_from_cfg)

        provider = self._get_provider(provider_id)
        ttl_from_provider = provider.default_ttl_seconds()
        if ttl_from_provider and ttl_from_provider > 0:
            return add_ttl(created_at, ttl_from_provider)
        return None

    def _create_or_rotate(
        self,
        key: str,
        provider_id: str,
        name_hint: str | None,
        previous: MailboxRecord | None,
        reason: str,
    ) -> MailboxRecord:
        provider = self._get_provider(provider_id)
        name = name_hint
        if not name and previous and isinstance(previous.meta, dict):
            meta_name = previous.meta.get("name_hint")
            if isinstance(meta_name, str) and meta_name.strip():
                name = meta_name.strip()

        created = provider.create_mailbox(name_hint=name)
        now_iso = utc_now_iso()
        created_at = created.created_at or now_iso
        expires_at = self._resolve_expires_at(provider_id, created, created_at)

        rotation_count = (previous.rotation_count + 1) if previous else 0
        meta: dict[str, Any] = {}
        if previous and isinstance(previous.meta, dict):
            meta.update(previous.meta)
        if isinstance(created.meta, dict):
            meta.update(created.meta)
        if name:
            meta["name_hint"] = name
        meta["last_rotation_reason"] = reason

        record = MailboxRecord(
            key=key,
            provider_id=provider_id,
            address=created.address,
            jwt=created.jwt,
            created_at=created_at,
            expires_at=expires_at,
            updated_at=now_iso,
            rotation_count=rotation_count,
            last_fetch_at=None,
            last_error=None,
            meta=meta,
        )
        self._store.upsert(record)
        return record
