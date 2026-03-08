"""Utilities for extracting verification codes from raw emails."""

from __future__ import annotations

import html
import quopri
import re
from email import policy
from email.parser import Parser


def _extract_code_from_text(text: str) -> str | None:
    normalized = re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()
    if not normalized:
        return None

    upper_text = normalized.upper()
    patterns = [
        r"(?:验证码|驗證碼)[^A-Z0-9]{0,30}([A-Z0-9]{6})",
        r"(?:VERIFICATION(?:\s*CODE)?|ONE[-\s]*TIME(?:\s*CODE)?|OTP)[^A-Z0-9]{0,30}([A-Z0-9]{6})",
        r"(?:CODE)[^A-Z0-9]{0,20}([A-Z0-9]{6})",
    ]
    for pattern in patterns:
        match = re.search(pattern, upper_text, flags=re.IGNORECASE)
        if match:
            return match.group(1).upper()

    match = re.search(r"\b([A-Z0-9]{6})\b", upper_text)
    if match:
        token = match.group(1).upper()
        if token not in {"GOOGLE", "GEMINI"}:
            return token
    return None


def _strip_html(text: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _maybe_decode_quoted_printable(text: str) -> str:
    if not text:
        return text
    if "=\r\n" in text or "=\n" in text or "=3D" in text or "=0A" in text:
        try:
            decoded = quopri.decodestring(text).decode("utf-8", errors="ignore")
            if decoded:
                return decoded
        except Exception:
            return text
    return text


def _extract_code_from_html(html_text: str) -> str | None:
    if not html_text:
        return None
    html_text = _maybe_decode_quoted_printable(html_text)
    if not html_text:
        return None

    span_match = re.search(
        r"<span[^>]*class=['\"]?verification-code['\"]?[^>]*>(.*?)</span>",
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if span_match:
        span_text = _strip_html(span_match.group(1)).upper()
        match = re.search(r"\b([A-Z0-9]{6})\b", span_text)
        if match:
            return match.group(1)

    stripped = _strip_html(html_text)
    if stripped:
        return _extract_code_from_text(stripped)
    return None


def _extract_body_only(raw_email: str) -> str:
    parts = re.split(r"\r?\n\r?\n", raw_email, maxsplit=1)
    if len(parts) == 2:
        return parts[1]
    return raw_email


def extract_verification_code(raw_email: str) -> str | None:
    if not isinstance(raw_email, str) or not raw_email.strip():
        return None

    html_candidates: list[str] = []
    text_candidates: list[str] = []

    try:
        message = Parser(policy=policy.default).parsestr(raw_email)
        if message.is_multipart():
            for part in message.walk():
                ctype = (part.get_content_type() or "").lower()
                if ctype not in {"text/plain", "text/html"}:
                    continue
                payload = part.get_payload(decode=True)
                charset = part.get_content_charset() or "utf-8"
                if isinstance(payload, (bytes, bytearray)):
                    text = payload.decode(charset, errors="ignore")
                elif isinstance(payload, str):
                    text = payload
                else:
                    text = ""
                if text:
                    if ctype == "text/html":
                        html_candidates.append(text)
                    else:
                        text_candidates.append(text)
        else:
            payload = message.get_payload(decode=True)
            charset = message.get_content_charset() or "utf-8"
            if isinstance(payload, (bytes, bytearray)):
                text = payload.decode(charset, errors="ignore")
                if text:
                    text_candidates.append(text)
    except Exception:
        pass

    for html_text in html_candidates:
        code = _extract_code_from_html(html_text)
        if code:
            return code

    for text in text_candidates:
        text = _maybe_decode_quoted_printable(text)
        code = _extract_code_from_text(text)
        if code:
            return code

    body_only = _maybe_decode_quoted_printable(_extract_body_only(raw_email))
    if "<" in body_only and ">" in body_only:
        code = _extract_code_from_html(body_only)
        if code:
            return code
        stripped = _strip_html(body_only)
        code = _extract_code_from_text(stripped)
        if code:
            return code

    return _extract_code_from_text(body_only)
