"""YAML ayarlarını doğrulanmış, değişmez nesnelere yükler."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

import yaml

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

Category = Literal["game", "engineering", "ai"]
CATEGORIES: tuple[Category, ...] = ("game", "engineering", "ai")
AfterWindow = Literal["tray", "show"]

_SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ConfigError(ValueError):
    """Bir ayar dosyası eksik, bozuk ya da geçersiz bir değer içeriyor."""


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    url: str
    category: Category
    weight: float = 1.0
    enabled: bool = True


@dataclass(frozen=True)
class FetchSettings:
    timeout_seconds: float
    retry_delays_seconds: tuple[int, ...]


@dataclass(frozen=True)
class Settings:
    classifier: str
    window_start: time
    window_end: time
    after_window: AfterWindow
    items_per_category: int
    max_age_hours: int
    freshness_half_life_hours: float
    max_per_source: int
    fetch: FetchSettings


def load_settings(config_dir: Path = CONFIG_DIR, *, include_local: bool = True) -> Settings:
    """settings.yaml dosyasını okur; settings.local.yaml varsa onu üstüne uygular."""
    data = _read_mapping(config_dir / "settings.yaml")
    local = config_dir / "settings.local.yaml"
    if include_local and local.exists():
        data = _merge(data, _read_mapping(local))
    return _parse_settings(data)


def load_sources(config_dir: Path = CONFIG_DIR) -> list[Source]:
    data = _read_mapping(config_dir / "sources.yaml")
    raw = data.get("sources")
    if not isinstance(raw, list) or not raw:
        raise ConfigError("sources.yaml: 'sources' boş olmayan bir liste olmalı")

    sources = [_parse_source(entry, index) for index, entry in enumerate(raw)]
    seen: set[str] = set()
    for source in sources:
        if source.id in seen:
            raise ConfigError(f"sources.yaml: '{source.id}' kimliği birden fazla kez kullanılmış")
        seen.add(source.id)
    return sources


def _read_mapping(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"{path.name} bulunamadı") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} okunamadı: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name}: en üst düzey bir eşleme olmalı")
    return data


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _parse_settings(data: dict[str, Any]) -> Settings:
    classifier = data.get("classifier")
    if not isinstance(classifier, str) or not classifier:
        raise ConfigError("settings: 'classifier' boş olmayan bir metin olmalı")

    window = data.get("display_window")
    if not isinstance(window, dict):
        raise ConfigError("settings: 'display_window' içinde start ve end olmalı")
    start = _parse_clock(window.get("start"), "display_window.start")
    end = _parse_clock(window.get("end"), "display_window.end")
    if start >= end:
        raise ConfigError("settings: display_window.start, end'den önce olmalı")

    after_window = data.get("after_window")
    if after_window not in ("tray", "show"):
        raise ConfigError("settings: 'after_window' tray ya da show olmalı")

    ranking = data.get("ranking")
    if not isinstance(ranking, dict):
        raise ConfigError("settings: 'ranking' bölümü eksik")

    fetch = data.get("fetch")
    if not isinstance(fetch, dict):
        raise ConfigError("settings: 'fetch' bölümü eksik")
    delays = fetch.get("retry_delays_seconds")
    if not isinstance(delays, list) or not all(_is_int(d) and d > 0 for d in delays):
        raise ConfigError("settings: fetch.retry_delays_seconds pozitif tam sayılardan oluşan bir liste olmalı")

    return Settings(
        classifier=classifier,
        window_start=start,
        window_end=end,
        after_window=cast(AfterWindow, after_window),
        items_per_category=_positive_int(data.get("items_per_category"), "items_per_category"),
        max_age_hours=_positive_int(data.get("max_age_hours"), "max_age_hours"),
        freshness_half_life_hours=_positive_number(
            ranking.get("freshness_half_life_hours"), "ranking.freshness_half_life_hours"
        ),
        max_per_source=_positive_int(ranking.get("max_per_source"), "ranking.max_per_source"),
        fetch=FetchSettings(
            timeout_seconds=_positive_number(fetch.get("timeout_seconds"), "fetch.timeout_seconds"),
            retry_delays_seconds=tuple(delays),
        ),
    )


def _parse_source(entry: Any, index: int) -> Source:
    where = f"sources.yaml: {index + 1}. kaynak"
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} bir eşleme olmalı")

    source_id = entry.get("id")
    if not isinstance(source_id, str) or not _SOURCE_ID.match(source_id):
        raise ConfigError(f"{where}: 'id' küçük harf, rakam, - ve _ içermeli")
    where = f"sources.yaml: '{source_id}'"

    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"{where}: 'name' boş olamaz")

    url = entry.get("url")
    if not isinstance(url, str) or not _is_web_url(url):
        raise ConfigError(f"{where}: 'url' http ya da https adresi olmalı")

    category = entry.get("category")
    if category not in CATEGORIES:
        raise ConfigError(f"{where}: 'category' {' ya da '.join(CATEGORIES)} olmalı")

    enabled = entry.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"{where}: 'enabled' true ya da false olmalı")

    return Source(
        id=source_id,
        name=name.strip(),
        url=url,
        category=cast(Category, category),
        weight=_positive_number(entry.get("weight", 1.0), f"{source_id}.weight"),
        enabled=enabled,
    )


def _parse_clock(value: Any, field: str) -> time:
    match = _CLOCK.match(value) if isinstance(value, str) else None
    if not match:
        raise ConfigError(f"settings: {field} SS:DD biçiminde olmalı (ör. \"11:00\")")
    return time(int(match[1]), int(match[2]))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _positive_int(value: Any, field: str) -> int:
    if not _is_int(value) or value < 1:
        raise ConfigError(f"settings: {field} pozitif bir tam sayı olmalı")
    return value


def _positive_number(value: Any, field: str) -> float:
    if not (_is_int(value) or isinstance(value, float)) or value <= 0:
        raise ConfigError(f"{field} pozitif bir sayı olmalı")
    return float(value)


def _is_web_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)
