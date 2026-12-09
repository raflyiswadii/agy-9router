"""Configuration and model resolution for the agy-9router bridge.

9router model IDs are user-defined. The bridge therefore works with two roles:

    fast   -> the model used for implementer-style work
    strong -> the model used for reviewer-style work

Users map those roles to their own 9router aliases in ~/.config/agy9/config.json.
"""

from __future__ import annotations

import json
import os
from typing import Any

DEFAULT_TIER_MAP = {
    "gemini-3.8-flash": "fast",
    "gemini-flash-latest": "fast",
    "gemini-flash-lite-latest": "fast",
    "gemini-4-argon": "strong",
    "gemini-4-carbon": "strong",
    "gemini-4-neon": "strong",
    "gemini-pro-latest": "strong",
}

DEFAULT_ALIASES = {
    "agy9-fast": "fast",
    "agy9-strong": "strong",
}


class ConfigError(RuntimeError):
    """Raised when the bridge cannot resolve its two role models."""


def _defaults() -> dict[str, Any]:
    return {
        "models": {
            "fast": os.environ.get("AGY9_FAST_MODEL", "").strip(),
            "strong": os.environ.get("AGY9_STRONG_MODEL", "").strip(),
        },
        "aliases": dict(DEFAULT_ALIASES),
        "tier_map": dict(DEFAULT_TIER_MAP),
    }


def load_config(path: str) -> dict[str, Any]:
    """Load and validate ~/.config/agy9/config.json."""
    defaults = _defaults()
    config: dict[str, Any] = defaults
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        config = {
            "models": {**defaults["models"], **(raw.get("models") or {})},
            "aliases": {**defaults["aliases"], **(raw.get("aliases") or {})},
            "tier_map": {**defaults["tier_map"], **(raw.get("tier_map") or {})},
        }
    # Environment variables win, useful for tests and CI.
    for role, env_name in (("fast", "AGY9_FAST_MODEL"), ("strong", "AGY9_STRONG_MODEL")):
        value = os.environ.get(env_name, "").strip()
        if value:
            config["models"][role] = value

    missing = [role for role in ("fast", "strong") if not config["models"].get(role)]
    if missing:
        raise ConfigError(
            "missing 9router model for: "
            + ", ".join(missing)
            + f". Edit {path} and set models.fast / models.strong, "
            "or set AGY9_FAST_MODEL / AGY9_STRONG_MODEL."
        )
    return config


def resolve_model(model: str, config: dict[str, Any]) -> str:
    """Resolve an agy model alias or tier-resolved ID to a 9router model ID."""
    models = config.get("models") or {}
    aliases = config.get("aliases") or {}
    tier_map = config.get("tier_map") or {}

    role = aliases.get(model)
    if role and models.get(role):
        return str(models[role])

    role = tier_map.get(model)
    if role and models.get(role):
        return str(models[role])

    if model in models and models[model]:
        return str(models[model])
    if model in {str(v) for v in models.values() if v}:
        return model

    lowered = model.lower()
    if "flash" in lowered and models.get("fast"):
        return str(models["fast"])
    if ("pro" in lowered or lowered.startswith("gemini-4-")) and models.get("strong"):
        return str(models["strong"])
    return model


def describe(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "fast": config["models"].get("fast"),
        "strong": config["models"].get("strong"),
        "aliases": config.get("aliases", {}),
        "tier_map": config.get("tier_map", {}),
    }