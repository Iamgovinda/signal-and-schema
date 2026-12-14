"""Configuration loading with environment-variable overrides."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "config" / "blog.config.json"


class ConfigError(RuntimeError):
    pass


ENV_OVERRIDES = {
    "SITE_URL": ("site", "url"),
    "BASE_PATH": ("site", "base_path"),
    "AI_PROVIDER": ("ai", "provider"),
    "AI_MODEL": ("ai", "model"),
    "PUBLISH_MODE": ("publishing", "mode"),
    "ARTICLE_MIN_WORDS": ("content", "min_words", int),
    "ARTICLE_MAX_WORDS": ("content", "max_words", int),
    "RESEARCH_ENABLED": ("research", "enabled", bool),
    "EMAIL_ENABLED": ("notifications", "email", "enabled", bool),
}


def _coerce_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _set_nested(config: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    target = config
    for key in path[:-1]:
        target = target.setdefault(key, {})
    target[path[-1]] = value


def _validate(config: dict[str, Any]) -> None:
    required = [
        ("site", "url"),
        ("publishing", "mode"),
        ("publishing", "content_dir"),
        ("ai", "provider"),
        ("ai", "model"),
        ("content", "categories"),
    ]
    for path in required:
        cursor: Any = config
        for key in path:
            if not isinstance(cursor, dict) or key not in cursor:
                raise ConfigError(f"Missing required config key: {'.'.join(path)}")
            cursor = cursor[key]

    if config["publishing"]["mode"] not in {"automatic", "approval"}:
        raise ConfigError("publishing.mode must be 'automatic' or 'approval'")

    categories = config["content"]["categories"]
    if not isinstance(categories, list) or not categories:
        raise ConfigError("content.categories must be a non-empty list")
    seen: set[str] = set()
    for category in categories:
        for key in ("slug", "name", "ideas"):
            if key not in category:
                raise ConfigError(f"Category {category.get('name', '?')} is missing '{key}'")
        if category["slug"] in seen:
            raise ConfigError(f"Duplicate category slug: {category['slug']}")
        seen.add(category["slug"])


def load_config(path: str | Path | None = None, use_env: bool = True) -> dict[str, Any]:
    if use_env:
        load_dotenv(ROOT / ".env", override=False)

    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)

    if use_env:
        for env_name, spec in ENV_OVERRIDES.items():
            raw = os.environ.get(env_name)
            if raw is None or raw == "":
                continue
            *keys, caster = spec if len(spec) == 3 and callable(spec[-1]) else [*spec, str]
            if isinstance(caster, bool) or caster is bool:
                value: Any = _coerce_bool(raw)
            elif caster is int:
                value = int(raw)
            else:
                value = raw
            _set_nested(config, tuple(keys), value)

    _validate(config)
    config["_config_path"] = str(config_path)
    return config


def category_by_slug(config: dict[str, Any], slug: str) -> dict[str, Any] | None:
    for category in config["content"]["categories"]:
        if category["slug"] == slug:
            return category
    return None


def category_by_name(config: dict[str, Any], name: str) -> dict[str, Any] | None:
    normalized = name.strip().lower()
    for category in config["content"]["categories"]:
        if category["name"].lower() == normalized or category["slug"] == normalized:
            return category
    return None


def apply_length_profile(config: dict[str, Any], profile: str | None) -> dict[str, Any]:
    """Apply a per-run article length profile to a loaded configuration."""
    normalized = (profile or "short").strip().lower()
    if normalized not in {"standard", "short"}:
        raise ConfigError(f"Unknown article length profile: {profile}")
    if normalized == "short":
        config["content"].update(
            {
                "min_words": 180,
                "target_min_words": 300,
                "target_max_words": 500,
                "max_words": 700,
                "min_h2_sections": 0,
                "interview_mode": True,
            }
        )
    else:
        config["content"].update(
            {
                "min_words": 900,
                "target_min_words": 1200,
                "target_max_words": 1800,
                "max_words": 2600,
                "min_h2_sections": 4,
                "interview_mode": False,
            }
        )
    return config


def content_dir(config: dict[str, Any]) -> Path:
    return ROOT / config["publishing"]["content_dir"]


def draft_dir(config: dict[str, Any]) -> Path:
    return ROOT / config["publishing"]["draft_dir"]


def history_path(config: dict[str, Any]) -> Path:
    return ROOT / config["publishing"]["history_file"]


def report_path(config: dict[str, Any]) -> Path:
    return ROOT / config["publishing"]["report_file"]


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Read values from blog.config.json")
    parser.add_argument("keys", nargs="*", help="Dot-separated keys, e.g. site.url")
    parser.add_argument("--config", default=None)
    parser.add_argument("--github-output", action="store_true", help="Write results to $GITHUB_OUTPUT")
    args = parser.parse_args()

    config = load_config(args.config)
    keys = args.keys or ["site.url", "site.base_path", "publishing.mode"]
    lines: list[str] = []
    for key in keys:
        cursor: Any = config
        for part in key.split("."):
            if not isinstance(cursor, dict) or part not in cursor:
                print(f"Unknown config key: {key}", file=sys.stderr)
                return 2
            cursor = cursor[part]
        lines.append(f"{key}={cursor}")

    for line in lines:
        print(line)

    output_file = os.environ.get("GITHUB_OUTPUT")
    if args.github_output and output_file:
        with open(output_file, "a", encoding="utf-8") as handle:
            for line in lines:
                handle.write(line.replace(".", "_") + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
