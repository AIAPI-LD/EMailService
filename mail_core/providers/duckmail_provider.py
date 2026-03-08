"""DuckMail provider implementation."""

from __future__ import annotations

import random
import re
import string
from typing import Any

import requests

from ..errors import ProviderAuthError, ProviderRequestError
from ..models import MailMessage, ProviderMailbox, add_ttl, utc_now_iso
from ..provider_base import MailProvider


class DuckMailProvider(MailProvider):
    def __init__(
        self,
        api_base: str = "https://api.duckmail.sbs",
        api_key: str | None = None,
        default_domain: str | None = None,
        token_ttl_seconds: int = 7 * 24 * 3600,
        request_timeout_sec: int = 15,
        create_max_retries: int = 6,
        password_length: int = 14,
    ) -> None:
        self.api_base = str(api_base or "https://api.duckmail.sbs").strip().rstrip("/")
        self.api_key = str(api_key or "").strip()
        self.default_domain = str(default_domain or "").strip().lower() or None
        self.token_ttl_seconds = int(token_ttl_seconds)
        self.request_timeout_sec = int(request_timeout_sec or 15)
        self.create_max_retries = max(1, int(create_max_retries or 1))
        self.password_length = max(8, int(password_length or 8))
        self._session = requests.Session()

    @property
    def provider_name(self) -> str:
        return "duckmail"

    def default_ttl_seconds(self) -> int | None:
        return self.token_ttl_seconds

    def close(self) -> None:
        self._session.close()

    def create_mailbox(self, name_hint: str | None = None) -> ProviderMailbox:
        domain = self._resolve_domain()
        base_local = self._sanitize_local_part(name_hint)
        if not base_local:
            base_local = self._random_local_part(8)
        if len(base_local) < 3:
            base_local = f"{base_local}{self._random_local_part(3)}"[:12]

        last_error: str | None = None
        for idx in range(self.create_max_retries):
            local_part = base_local if idx == 0 else self._append_suffix(base_local, idx)
            address = f"{local_part}@{domain}"
            password = self._random_password(self.password_length)

            account = self._create_account(address=address, password=password)
            if account is None:
                continue

            token_payload = self._create_token(address=address, password=password)
            token = str(token_payload.get("token") or token_payload.get("access_token") or "").strip()
            account_id = str(token_payload.get("id") or account.get("id") or "").strip()
            if not token:
                last_error = "DuckMail /token returned empty token"
                continue

            created_at = str(account.get("createdAt") or utc_now_iso()).strip()
            expires_at = add_ttl(created_at, self.token_ttl_seconds) if self.token_ttl_seconds > 0 else None
            return ProviderMailbox(
                jwt=token,
                address=address.lower(),
                created_at=created_at,
                expires_at=expires_at,
                meta={
                    "account_id": account_id,
                    "domain": domain,
                    "provider": "duckmail",
                },
            )

        raise ProviderRequestError(last_error or "Failed to create DuckMail mailbox after retries.")

    def fetch_messages(self, jwt: str, limit: int = 20, offset: int = 0) -> list[MailMessage]:
        token = str(jwt or "").strip()
        if not token:
            raise ProviderAuthError("Empty DuckMail bearer token.")

        per_page = max(1, min(100, int(limit or 20)))
        page = max(1, int(offset // per_page) + 1)
        payload = self._request_json(
            "GET",
            "/messages",
            bearer=token,
            params={"page": page},
        )
        rows = payload.get("hydra:member")
        if not isinstance(rows, list):
            return []

        messages: list[MailMessage] = []
        for row in rows[:per_page]:
            if not isinstance(row, dict):
                continue
            msg_id = self._normalize_resource_id(row.get("id"))
            if not msg_id:
                continue
            raw = self._fetch_raw_source(token=token, message_id=msg_id)
            if raw is None:
                raw = self._fallback_message_text(token=token, message_id=msg_id, summary=row)
            if not raw:
                continue
            messages.append(
                MailMessage(
                    raw=raw,
                    subject=self._to_text(row.get("subject")),
                    from_addr=self._extract_sender(row.get("from")),
                    to_addr=self._extract_first_recipient(row.get("to")),
                    received_at=self._to_text(row.get("createdAt")),
                    message_id=self._to_text(row.get("msgid")) or msg_id,
                    meta=row,
                )
            )
        return messages

    def _resolve_domain(self) -> str:
        if self.default_domain:
            return self.default_domain

        payload = self._request_json("GET", "/domains", allow_auth_optional=True, params={"page": 1})
        rows = payload.get("hydra:member")
        if not isinstance(rows, list):
            raise ProviderRequestError("DuckMail /domains returned invalid data.")
        for row in rows:
            if not isinstance(row, dict):
                continue
            domain = str(row.get("domain") or "").strip().lower()
            if domain:
                return domain
        raise ProviderRequestError("No available domain returned by DuckMail /domains.")

    def _create_account(self, address: str, password: str) -> dict[str, Any] | None:
        res = self._request(
            "POST",
            "/accounts",
            json={"address": address, "password": password},
            allow_auth_optional=True,
            raise_for_error=False,
        )
        if res.status_code in (200, 201):
            return self._safe_json(res, "DuckMail /accounts")
        if res.status_code == 409:
            return None
        self._raise_by_status(res, endpoint="/accounts")
        return None

    def _create_token(self, address: str, password: str) -> dict[str, Any]:
        payload = self._request_json(
            "POST",
            "/token",
            json={"address": address, "password": password},
        )
        return payload

    def _fetch_raw_source(self, token: str, message_id: str) -> str | None:
        try:
            payload = self._request_json("GET", f"/sources/{message_id}", bearer=token)
        except ProviderRequestError:
            return None
        data = payload.get("data")
        if isinstance(data, str) and data.strip():
            return data
        return None

    def _fallback_message_text(self, token: str, message_id: str, summary: dict[str, Any]) -> str | None:
        try:
            detail = self._request_json("GET", f"/messages/{message_id}", bearer=token)
        except ProviderRequestError:
            detail = {}

        text_body = self._to_text(detail.get("text")) if isinstance(detail, dict) else None
        html_body = None
        if isinstance(detail, dict):
            html = detail.get("html")
            if isinstance(html, list) and html:
                html_body = self._to_text(html[0])
            elif isinstance(html, str):
                html_body = self._to_text(html)

        subject = self._to_text(summary.get("subject")) or self._to_text(detail.get("subject") if isinstance(detail, dict) else None)
        sender = self._extract_sender(summary.get("from")) or self._extract_sender(detail.get("from") if isinstance(detail, dict) else None)
        recipient = self._extract_first_recipient(summary.get("to")) or self._extract_first_recipient(detail.get("to") if isinstance(detail, dict) else None)

        parts: list[str] = []
        if sender:
            parts.append(f"From: {sender}")
        if recipient:
            parts.append(f"To: {recipient}")
        if subject:
            parts.append(f"Subject: {subject}")
        parts.append("")
        if text_body:
            parts.append(text_body)
        elif html_body:
            parts.append(html_body)
        else:
            return None
        return "\n".join(parts)

    def _request_json(
        self,
        method: str,
        endpoint: str,
        bearer: str | None = None,
        allow_auth_optional: bool = False,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        res = self._request(
            method=method,
            endpoint=endpoint,
            bearer=bearer,
            allow_auth_optional=allow_auth_optional,
            params=params,
            json=json,
            raise_for_error=True,
        )
        return self._safe_json(res, f"DuckMail {endpoint}")

    def _request(
        self,
        method: str,
        endpoint: str,
        bearer: str | None = None,
        allow_auth_optional: bool = False,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        raise_for_error: bool = True,
    ) -> requests.Response:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        auth_value = None
        if bearer:
            auth_value = f"Bearer {bearer}"
        elif self.api_key:
            auth_value = f"Bearer {self.api_key}"
        if auth_value:
            headers["Authorization"] = auth_value
        elif not allow_auth_optional:
            # Some endpoints (e.g. /token) need no auth and are still valid.
            pass

        try:
            res = self._session.request(
                method=method.upper(),
                url=f"{self.api_base}{endpoint}",
                headers=headers,
                params=params,
                json=json,
                timeout=self.request_timeout_sec,
            )
        except requests.RequestException as exc:
            raise ProviderRequestError(f"DuckMail request failed {method} {endpoint}: {exc}") from exc

        if raise_for_error:
            self._raise_by_status(res, endpoint=endpoint)
        return res

    def _raise_by_status(self, res: requests.Response, endpoint: str) -> None:
        if 200 <= res.status_code < 300:
            return
        message = self._extract_error_message(res)
        if res.status_code in (401, 403):
            raise ProviderAuthError(f"DuckMail auth failed {endpoint}: {message}")
        raise ProviderRequestError(f"DuckMail request failed {endpoint} ({res.status_code}): {message}")

    def _extract_error_message(self, res: requests.Response) -> str:
        try:
            payload = res.json()
            if isinstance(payload, dict):
                detail = payload.get("message") or payload.get("error")
                if detail:
                    return str(detail)
        except Exception:
            pass
        text = (res.text or "").strip()
        return text or "unknown error"

    def _safe_json(self, res: requests.Response, label: str) -> dict[str, Any]:
        try:
            payload = res.json() if res.content else {}
        except Exception as exc:
            raise ProviderRequestError(f"{label} returned invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ProviderRequestError(f"{label} response must be a JSON object.")
        return payload

    def _to_text(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text if text else None

    def _sanitize_local_part(self, text: str | None) -> str:
        cleaned = re.sub(r"[^a-z0-9._-]", "", str(text or "").strip().lower())
        cleaned = cleaned[:32]
        return cleaned

    def _append_suffix(self, local_part: str, attempt: int) -> str:
        suffix = self._random_local_part(min(6, 2 + attempt))
        merged = f"{local_part}{suffix}"
        return merged[:32]

    def _random_local_part(self, length: int) -> str:
        pool = string.ascii_lowercase + string.digits
        return "".join(random.choice(pool) for _ in range(max(1, length)))

    def _random_password(self, length: int) -> str:
        pool = string.ascii_letters + string.digits
        return "".join(random.choice(pool) for _ in range(max(8, length)))

    def _extract_sender(self, value: Any) -> str | None:
        if not isinstance(value, dict):
            return self._to_text(value)
        address = self._to_text(value.get("address"))
        name = self._to_text(value.get("name"))
        if name and address:
            return f"{name} <{address}>"
        return address or name

    def _extract_first_recipient(self, value: Any) -> str | None:
        if isinstance(value, list) and value:
            first = value[0]
            if isinstance(first, dict):
                address = self._to_text(first.get("address"))
                name = self._to_text(first.get("name"))
                if name and address:
                    return f"{name} <{address}>"
                return address or name
            return self._to_text(first)
        return self._to_text(value)

    def _normalize_resource_id(self, value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        # Accept either "uuid" or IRI-like "/messages/uuid".
        if "/" in raw:
            raw = raw.rstrip("/").split("/")[-1]
        return raw.strip()
