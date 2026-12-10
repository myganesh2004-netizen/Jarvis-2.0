"""Named secret storage backed by JARVIS's protected settings store."""
from __future__ import annotations

from core import secretstore
from memory.config_manager import load_api_keys, update_config

_FIELD = "plugin_secrets"


def get_secret(name: str) -> str:
    key = str(name or "").strip()
    if not key:
        return ""
    values = load_api_keys().get(_FIELD)
    stored = values.get(key, "") if isinstance(values, dict) else ""
    return secretstore.reveal(stored, f"plugin-secret:{key}") if stored else ""


def set_secret(name: str, value: str) -> None:
    key = str(name or "").strip()
    if not key:
        raise ValueError("A secret name is required.")
    values = load_api_keys().get(_FIELD)
    values = dict(values) if isinstance(values, dict) else {}
    text = str(value or "")
    if text:
        values[key] = secretstore.protect(text, f"plugin-secret:{key}")
    else:
        values.pop(key, None)
    update_config(**{_FIELD: values})


def delete_secret(name: str) -> None:
    set_secret(name, "")
