from datetime import time
from pathlib import Path

import pytest

from app.config import CONFIG_DIR, ConfigError, load_settings, load_sources

SETTINGS = """\
classifier: rules
display_window: {start: "11:00", end: "12:00"}
after_window: tray
items_per_category: 6
max_age_hours: 36
ranking: {freshness_half_life_hours: 24, max_per_source: 2}
fetch: {timeout_seconds: 15, retry_delays_seconds: [60, 300]}
"""

SOURCE = """\
  - id: {id}
    name: Example
    url: {url}
    category: {category}
"""


def write(directory: Path, name: str, text: str) -> None:
    (directory / name).write_text(text, encoding="utf-8")


def sources_yaml(*entries: dict[str, str]) -> str:
    defaults = {"id": "example", "url": "https://example.com/feed", "category": "game"}
    return "sources:\n" + "".join(SOURCE.format(**(defaults | e)) for e in entries)


def testShippedConfigLoads():
    settings = load_settings(CONFIG_DIR, include_local=False)
    sources = load_sources(CONFIG_DIR)

    assert settings.window_start == time(13, 0)
    assert settings.after_window == "show"
    assert settings.items_per_category == 6
    assert {s.category for s in sources} == {"game", "engineering", "ai"}


def testLocalFileOverridesOnlyItsKeys(tmp_path):
    write(tmp_path, "settings.yaml", SETTINGS)
    write(tmp_path, "settings.local.yaml", "display_window: {start: '10:30'}\nmax_age_hours: 24\n")

    settings = load_settings(tmp_path)

    assert settings.window_start == time(10, 30)
    assert settings.window_end == time(12, 0)
    assert settings.max_age_hours == 24
    assert settings.fetch.retry_delays_seconds == (60, 300)


def testWindowMustStartBeforeEnd(tmp_path):
    write(tmp_path, "settings.yaml", SETTINGS.replace('"11:00"', '"12:30"'))

    with pytest.raises(ConfigError, match="önce"):
        load_settings(tmp_path)


@pytest.mark.parametrize("clock", ["24:00", "9:00", "11.00"])
def testMalformedClockIsRejected(tmp_path, clock):
    write(tmp_path, "settings.yaml", SETTINGS.replace('"11:00"', f'"{clock}"'))

    with pytest.raises(ConfigError, match="SS:DD"):
        load_settings(tmp_path)


def testMissingSettingsFileIsReported(tmp_path):
    with pytest.raises(ConfigError, match="bulunamadı"):
        load_settings(tmp_path)


def testSourceDefaultsApply(tmp_path):
    write(tmp_path, "sources.yaml", sources_yaml({}))

    [source] = load_sources(tmp_path)

    assert source.weight == 1.0
    assert source.enabled is True


def testDuplicateSourceIdIsRejected(tmp_path):
    write(tmp_path, "sources.yaml", sources_yaml({}, {}))

    with pytest.raises(ConfigError, match="birden fazla"):
        load_sources(tmp_path)


@pytest.mark.parametrize("url", ["ftp://example.com/feed", "javascript:alert(1)", "example.com/feed"])
def testNonWebUrlIsRejected(tmp_path, url):
    write(tmp_path, "sources.yaml", sources_yaml({"url": url}))

    with pytest.raises(ConfigError, match="http"):
        load_sources(tmp_path)


def testUnknownCategoryIsRejected(tmp_path):
    write(tmp_path, "sources.yaml", sources_yaml({"category": "sports"}))

    with pytest.raises(ConfigError, match="category"):
        load_sources(tmp_path)
