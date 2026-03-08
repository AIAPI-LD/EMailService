"""Configuration loader for mail_core."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .errors import ConfigError
from .models import MailConfig, ProviderConfig


def _resolve_env_token(text: str) -> str:
    value = str(text).strip()
    if value.startswith("${") and value.endswith("}") and len(value) > 3:
        env_name = value[2:-1].strip()
        return os.getenv(env_name, "")
    return value


def _resolve_env_values(payload: Any) -> Any:
    if isinstance(payload, dict):
        return {k: _resolve_env_values(v) for k, v in payload.items()}
    if isinstance(payload, list):
        return [_resolve_env_values(v) for v in payload]
    if isinstance(payload, str):
        return _resolve_env_token(payload)
    return payload


def _inject_env_mapped_secrets(provider_id: str, options: dict[str, Any]) -> dict[str, Any]:
    resolved = dict(options)
    for key in list(resolved.keys()):
        if not key.endswith("_env"):
            continue
        env_var_name = str(resolved.get(key) or "").strip()
        if not env_var_name:
            continue
        env_value = os.getenv(env_var_name, "")
        target_key = key[:-4]
        if not env_value:
            raise ConfigError(
                f"Provider '{provider_id}' expects env var '{env_var_name}' for '{target_key}', but it is empty."
            )
        if not resolved.get(target_key):
            resolved[target_key] = env_value
        del resolved[key]
    return resolved


def load_mail_config(config_path: str) -> MailConfig:
    path = Path(config_path).expanduser().resolve()
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ConfigError(f"Failed to read config JSON '{path}': {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("Config root must be a JSON object.")

    payload = _resolve_env_values(raw)
    providers_raw = payload.get("providers")
    if not isinstance(providers_raw, dict) or not providers_raw:
        raise ConfigError("Config field 'providers' must be a non-empty object.")

    default_provider_id = str(payload.get("default_provider_id") or "").strip()
    if not default_provider_id:
        default_provider_id = next(iter(providers_raw.keys()))

    store_cfg = payload.get("store") if isinstance(payload.get("store"), dict) else {}
    store_path_raw = str(store_cfg.get("path") or "./data/mailboxes.json")
    store_path = str((path.parent / store_path_raw).resolve()) if not Path(store_path_raw).is_absolute() else store_path_raw

    providers: dict[str, ProviderConfig] = {}
    for provider_id, item in providers_raw.items():
        if not isinstance(item, dict):
            raise ConfigError(f"Provider '{provider_id}' config must be an object.")
        provider_type = str(item.get("type") or "").strip()
        if not provider_type:
            raise ConfigError(f"Provider '{provider_id}' missing required field 'type'.")

        options = {k: v for k, v in item.items() if k != "type"}
        options = _inject_env_mapped_secrets(provider_id, options)
        providers[str(provider_id)] = ProviderConfig(id=str(provider_id), type=provider_type, options=options)

    if default_provider_id not in providers:
        raise ConfigError(
            f"default_provider_id '{default_provider_id}' not found in providers: {', '.join(providers.keys())}"
        )

    return MailConfig(
        default_provider_id=default_provider_id,
        store_path=store_path,
        providers=providers,
        base_dir=str(path.parent),
    )
