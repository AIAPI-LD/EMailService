"""Cloudflare Worker provider implementation."""

from __future__ import annotations

import random
import re
import string
from typing import Any

import requests

from ..errors import ProviderAuthError, ProviderRequestError
from ..models import MailMessage, ProviderMailbox, add_ttl, utc_now_iso
from ..provider_base import MailProvider


class CloudflareWorkerProvider(MailProvider):
    def __init__(
        self,
        worker_domain: str,
        email_domain: str,
        admin_password: str,
        token_ttl_seconds: int | None = None,
        request_timeout_sec: int = 15,
        enable_prefix: bool = True,
    ) -> None:
        self.worker_domain = str(worker_domain or "").strip()
        self.email_domain = str(email_domain or "").strip().lower()
        self.admin_password = str(admin_password or "").strip()
        self.request_timeout_sec = int(request_timeout_sec or 15)
        self.enable_prefix = bool(enable_prefix)
        self.token_ttl_seconds = int(token_ttl_seconds) if token_ttl_seconds else None
        self._session = requests.Session()

        missing: list[str] = []
        if not self.worker_domain:
            missing.append("worker_domain")
        if not self.email_domain:
            missing.append("email_domain")
        if not self.admin_password:
            missing.append("admin_password")
        if missing:
            raise ValueError(f"CloudflareWorkerProvider missing fields: {', '.join(missing)}")

    @property
    def provider_name(self) -> str:
        return "cloudflare_worker"

    def default_ttl_seconds(self) -> int | None:
        return self.token_ttl_seconds

    def close(self) -> None:
        self._session.close()

    def create_mailbox(self, name_hint: str | None = None) -> ProviderMailbox:
        normalized_name = self._sanitize_name(name_hint or self._random_name())
        if not normalized_name:
            normalized_name = self._random_name()
        normalized_domain = self.email_domain
        if not normalized_domain:
            raise ProviderRequestError("email_domain is empty")

        url = f"{self._base_url()}/admin/new_address"
        try:
            res = self._session.post(
                url,
                json={
                    "enablePrefix": self.enable_prefix,
                    "name": normalized_name,
                    "domain": normalized_domain,
                },
                headers={
                    "x-admin-auth": self.admin_password,
                    "Content-Type": "application/json",
                },
                timeout=self.request_timeout_sec,
            )
        except requests.RequestException as exc:
            raise ProviderRequestError(f"Failed to create mailbox: {exc}") from exc

        if res.status_code in (401, 403):
            raise ProviderAuthError(f"Provider rejected admin auth ({res.status_code})")
        if res.status_code != 200:
            raise ProviderRequestError(f"Create mailbox failed ({res.status_code}): {res.text}")

        try:
            payload = res.json()
        except Exception as exc:
            raise ProviderRequestError(f"Create mailbox returned invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ProviderRequestError("Create mailbox response must be an object.")

        jwt = str(payload.get("jwt") or "").strip()
        address = str(payload.get("address") or "").strip().lower()
        if not jwt or not address:
            raise ProviderRequestError("Create mailbox response missing jwt/address.")

        created_at = utc_now_iso()
        expires_at = add_ttl(created_at, self.token_ttl_seconds) if self.token_ttl_seconds else None
        return ProviderMailbox(
            jwt=jwt,
            address=address,
            created_at=created_at,
            expires_at=expires_at,
            meta={"name_hint": normalized_name, "domain": normalized_domain},
        )

    def fetch_messages(self, jwt: str, limit: int = 20, offset: int = 0) -> list[MailMessage]:
        token = str(jwt or "").strip()
        if not token:
            raise ProviderAuthError("Empty mailbox jwt token.")

        url = f"{self._base_url()}/api/mails"
        try:
            res = self._session.get(
                url,
                params={"limit": int(limit), "offset": int(offset)},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                timeout=self.request_timeout_sec,
            )
        except requests.RequestException as exc:
            raise ProviderRequestError(f"Failed to fetch mails: {exc}") from exc

        if res.status_code in (401, 403):
            raise ProviderAuthError(f"Mailbox jwt invalid/expired ({res.status_code}).")
        if res.status_code != 200:
            raise ProviderRequestError(f"Fetch mails failed ({res.status_code}): {res.text}")

        try:
            payload = res.json() if res.content else {}
        except Exception as exc:
            raise ProviderRequestError(f"Fetch mails returned invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            return []

        rows = payload.get("results")
        if not isinstance(rows, list):
            return []

        messages: list[MailMessage] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw = row.get("raw")
            if not isinstance(raw, str) or not raw.strip():
                continue
            messages.append(
                MailMessage(
                    raw=raw,
                    subject=self._to_text(row.get("subject")),
                    from_addr=self._to_text(row.get("from")),
                    to_addr=self._to_text(row.get("to")),
                    received_at=self._to_text(row.get("createdAt") or row.get("created_at")),
                    message_id=self._to_text(row.get("id") or row.get("messageId")),
                    meta=row,
                )
            )
        return messages

    def _base_url(self) -> str:
        if self.worker_domain.startswith(("http://", "https://")):
            return self.worker_domain.rstrip("/")
        return f"https://{self.worker_domain}"

    def _sanitize_name(self, name: str) -> str:
        cleaned = re.sub(r"[^a-z0-9._-]", "", str(name or "").strip().lower())
        return cleaned[:64]

    def _random_name(self) -> str:
        letters1 = "".join(random.choices(string.ascii_lowercase, k=random.randint(4, 6)))
        numbers = "".join(random.choices(string.digits, k=random.randint(1, 3)))
        letters2 = "".join(random.choices(string.ascii_lowercase, k=random.randint(0, 5)))
        return letters1 + numbers + letters2

    def _to_text(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text if text else None
