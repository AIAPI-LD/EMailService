"""GPTMail provider implementation."""

from __future__ import annotations

from typing import Any

import requests

from ..errors import ProviderAuthError, ProviderRequestError
from ..models import MailMessage, ProviderMailbox, utc_now_iso
from ..provider_base import MailProvider


class GPTMailProvider(MailProvider):
    """Adapter for GPTMail API where email address is used as mailbox token.

    Design decision: GPTMail records are non-expiring in local store by default.
    This provider does not expose TTL configuration.
    """

    DEFAULT_HEADERS = {
        "accept": "*/*",
        "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
        "cache-control": "no-cache",
        "content-type": "application/json",
        "pragma": "no-cache",
        "referer": "https://mail.chatgpt.org.uk/",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/145.0.0.0 Safari/537.36"
        ),
    }

    def __init__(
        self,
        base_url: str = "https://mail.chatgpt.org.uk",
        request_timeout_sec: int = 10,
        extra_headers: dict[str, Any] | None = None,
    ) -> None:
        self.base_url = str(base_url or "https://mail.chatgpt.org.uk").strip().rstrip("/")
        self.request_timeout_sec = int(request_timeout_sec or 10)
        self._session = requests.Session()
        self._headers = dict(self.DEFAULT_HEADERS)
        if isinstance(extra_headers, dict):
            for key, value in extra_headers.items():
                key_text = str(key or "").strip()
                value_text = str(value or "").strip()
                if key_text and value_text:
                    self._headers[key_text] = value_text

    @property
    def provider_name(self) -> str:
        return "gpt_mail"

    def default_ttl_seconds(self) -> int | None:
        return None

    def is_non_expiring(self) -> bool:
        return True

    def close(self) -> None:
        self._session.close()

    def create_mailbox(self, name_hint: str | None = None) -> ProviderMailbox:
        del name_hint  # API does not support caller-specified local-part.
        payload = self._request_json("GET", "/api/generate-email")

        success = bool(payload.get("success"))
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        email = str(data.get("email") or "").strip().lower()
        if not success or not email:
            message = str(payload.get("error") or "failed to generate email").strip()
            raise ProviderRequestError(f"GPTMail create mailbox failed: {message}")

        created_at = utc_now_iso()
        return ProviderMailbox(
            jwt=email,
            address=email,
            created_at=created_at,
            expires_at=None,
            meta={"provider": "gptmail", "token_mode": "email_as_token"},
        )

    def fetch_messages(self, jwt: str, limit: int = 20, offset: int = 0) -> list[MailMessage]:
        email = str(jwt or "").strip().lower()
        if not email:
            raise ProviderAuthError("Empty GPTMail mailbox token (email).")

        payload = self._request_json("GET", "/api/emails", params={"email": email})
        success = bool(payload.get("success"))
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        emails = data.get("emails")
        if not success:
            message = str(payload.get("error") or "fetch emails failed").strip()
            raise ProviderRequestError(f"GPTMail fetch emails failed: {message}")
        if not isinstance(emails, list):
            return []

        start = max(0, int(offset or 0))
        end = start + max(0, int(limit or 20))
        rows = emails[start:end]

        messages: list[MailMessage] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            html = str(row.get("html_content") or "").strip()
            text = str(row.get("content") or "").strip()
            raw = (html + "\n" + text).strip() if html and text else (html or text)
            if not raw:
                continue
            messages.append(
                MailMessage(
                    raw=raw,
                    subject=self._to_text(row.get("subject")),
                    from_addr=self._to_text(row.get("from")),
                    to_addr=email,
                    received_at=self._to_text(row.get("created_at") or row.get("date") or row.get("time")),
                    message_id=self._to_text(row.get("id") or row.get("message_id")),
                    meta=row,
                )
            )
        return messages

    def _request_json(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            res = self._session.request(
                method=method.upper(),
                url=f"{self.base_url}{endpoint}",
                params=params,
                headers=self._headers,
                timeout=self.request_timeout_sec,
            )
        except requests.RequestException as exc:
            raise ProviderRequestError(f"GPTMail request failed {method} {endpoint}: {exc}") from exc

        if res.status_code in (401, 403):
            raise ProviderAuthError(f"GPTMail auth failed ({res.status_code})")
        if res.status_code in (400, 404, 422):
            # For this provider, invalid mailbox queries are treated as token invalid.
            raise ProviderAuthError(f"GPTMail mailbox invalid ({res.status_code}): {res.text}")
        if not (200 <= res.status_code < 300):
            raise ProviderRequestError(f"GPTMail request failed ({res.status_code}): {res.text}")

        try:
            payload = res.json() if res.content else {}
        except Exception as exc:
            raise ProviderRequestError(f"GPTMail invalid JSON response: {exc}") from exc
        if not isinstance(payload, dict):
            raise ProviderRequestError("GPTMail response must be a JSON object.")
        return payload

    def _to_text(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text if text else None
