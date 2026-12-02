import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.models import FetchedEntry
from app.store.db import (
    MIGRATIONS_DIR,
    Database,
    MigrationError,
    SourceState,
    default_data_dir,
)

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def entry(url: str, published_at: datetime | None = NOW, **fields) -> FetchedEntry:
    values = {
        "source_id": "example",
        "canonical_url": url,
        "title": "Başlık",
        "excerpt": None,
        "published_at": published_at,
        "fetched_at": NOW,
    }
    return FetchedEntry(**(values | fields))


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "pigeon.db") as database:
        yield database


def migrations(tmp_path: Path, *scripts: str) -> Path:
    directory = tmp_path / "migrations"
    directory.mkdir()
    for number, script in enumerate(scripts, start=1):
        (directory / f"{number:03d}_step.sql").write_text(script, encoding="utf-8")
    return directory


def testFreshDatabaseReachesLatestVersion(db):
    assert db.schema_version == len(list(MIGRATIONS_DIR.glob("*.sql")))


def testReopeningDoesNotRerunMigrations(tmp_path):
    path = tmp_path / "pigeon.db"
    Database(path).close()

    with Database(path) as reopened:
        assert reopened.schema_version >= 1


def testFailedMigrationRollsBack(tmp_path):
    directory = migrations(
        tmp_path,
        "CREATE TABLE first (id INTEGER);",
        "CREATE TABLE second (id INTEGER); INSERT INTO missing VALUES (1);",
    )
    path = tmp_path / "pigeon.db"

    with pytest.raises(MigrationError, match="002"):
        Database(path, directory)

    conn = sqlite3.connect(path)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    assert version == 1
    assert tables == {"first"}


def testGapInMigrationNumbersIsRejected(tmp_path):
    directory = migrations(tmp_path, "SELECT 1;")
    (directory / "003_later.sql").write_text("SELECT 1;", encoding="utf-8")

    with pytest.raises(MigrationError, match="boşluksuz"):
        Database(tmp_path / "pigeon.db", directory)


def testNewerDatabaseIsRefused(tmp_path):
    path = tmp_path / "pigeon.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 99")
    conn.close()

    with pytest.raises(MigrationError, match="99"):
        Database(path)


def testSameUrlIsStoredOnce(db):
    assert db.add_entries([entry("https://a.example/1"), entry("https://a.example/2")]) == 2
    assert db.add_entries([entry("https://a.example/1", title="Yeni başlık")]) == 0

    titles = [item.title for item in db.items_since(NOW - timedelta(days=1))]
    assert titles.count("Başlık") == 2


def testItemsSinceUsesFetchTimeWithoutDate(db):
    db.add_entries([
        entry("https://a.example/old", published_at=NOW - timedelta(hours=40)),
        entry("https://a.example/new", published_at=NOW - timedelta(hours=2)),
        entry("https://a.example/undated", published_at=None),
    ])

    urls = [item.canonical_url for item in db.items_since(NOW - timedelta(hours=36))]

    assert urls == ["https://a.example/undated", "https://a.example/new"]


def testOffsetTimesAreStoredAsUtc(db):
    istanbul = timezone(timedelta(hours=3))
    db.add_entries([entry("https://a.example/1", published_at=datetime(2026, 12, 1, 12, 0, tzinfo=istanbul))])

    [item] = db.items_since(NOW - timedelta(hours=1))

    assert item.published_at == NOW
    assert item.published_at.utcoffset() == timedelta(0)


def testNaiveTimeIsRejected(db):
    with pytest.raises(ValueError, match="Saat dilimi"):
        db.add_entries([entry("https://a.example/1", published_at=datetime(2026, 12, 1, 9, 0))])


def testUnknownSourceHasEmptyState(db):
    assert db.get_source_state("never-fetched") == SourceState("never-fetched")


def testSourceStateRoundTrips(db):
    first = SourceState("example", etag='"abc"', last_fetched_at=NOW, last_status="ok")
    second = SourceState(
        "example",
        etag='"abc"',
        last_modified="Tue, 01 Dec 2026 08:00:00 GMT",
        last_fetched_at=NOW + timedelta(hours=1),
        last_status="error",
        last_error="zaman aşımı",
        consecutive_failures=2,
    )

    db.save_source_state(first)
    db.save_source_state(second)

    assert db.get_source_state("example") == second


def testClassificationIsNeverOverwritten(db):
    db.add_entries([entry("https://a.example/1")])
    conn = sqlite3.connect(db.path)
    insert = (
        "INSERT INTO classifications (item_id, classifier_name, classifier_version, category,"
        " topics, relevance, reasons, created_at) VALUES (1, 'rules', '1', 'game', '[]', 0.5, '[]', 'x')"
    )
    conn.execute(insert)
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert)
    conn.close()


def testDataDirOverrideWins(monkeypatch, tmp_path):
    monkeypatch.setenv("PIGEON_DATA_DIR", str(tmp_path))
    assert default_data_dir() == tmp_path


def testDataDirDefaultsToLocalAppData(monkeypatch, tmp_path):
    monkeypatch.delenv("PIGEON_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_data_dir() == tmp_path / "Pigeon"


def testAiCategoryIsAccepted(db):
    db.add_entries([entry("https://a.example/1")])
    conn = sqlite3.connect(db.path)
    conn.execute(
        "INSERT INTO classifications (item_id, classifier_name, classifier_version, category,"
        " topics, relevance, reasons, created_at) VALUES (1, 'rules', '1', 'ai', '[]', 0.5, '[]', 'x')"
    )
    conn.commit()
    conn.close()


def testAiMigrationKeepsExistingRows(tmp_path):
    staged = tmp_path / "migrations"
    staged.mkdir()
    (staged / "001_init.sql").write_text((MIGRATIONS_DIR / "001_init.sql").read_text(encoding="utf-8"), encoding="utf-8")
    path = tmp_path / "pigeon.db"
    with Database(path, staged) as old:
        old.add_entries([entry("https://a.example/1")])
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO classifications (item_id, classifier_name, classifier_version, category,"
        " topics, relevance, reasons, created_at) VALUES (1, 'rules', '1', 'game', '[\"x\"]', 0.5, '[]', 'x')"
    )
    conn.commit()
    conn.close()

    with Database(path):
        pass

    conn = sqlite3.connect(path)
    rows = conn.execute("SELECT category, topics FROM classifications").fetchall()
    conn.close()
    assert rows == [("game", '["x"]')]


def testSetClustersWritesClusterIds(db):
    db.add_entries([entry("https://a.example/1"), entry("https://a.example/2")])

    db.set_clusters([1, 2], {1: 1, 2: 1})

    assert {item.id: item.cluster_id for item in db.items_since(NOW - timedelta(days=1))} == {1: 1, 2: 1}


def testSetClustersClearsItemsOutsideClusters(db):
    db.add_entries([entry("https://a.example/1"), entry("https://a.example/2")])
    db.set_clusters([1, 2], {1: 1, 2: 1})

    db.set_clusters([1, 2], {})

    assert {item.cluster_id for item in db.items_since(NOW - timedelta(days=1))} == {None}


def testSetClustersLeavesOtherItemsAlone(db):
    db.add_entries([entry("https://a.example/1"), entry("https://a.example/2")])
    db.set_clusters([1, 2], {1: 1, 2: 1})

    db.set_clusters([1], {})

    assert {item.id: item.cluster_id for item in db.items_since(NOW - timedelta(days=1))} == {1: None, 2: 1}


def testShownItemsCanStopBeforeToday(db):
    db.record_run("manual", NOW - timedelta(days=1), [1, 2])
    db.record_run("manual", NOW, [3])

    assert db.shown_item_ids(NOW - timedelta(days=3)) == {1, 2, 3}
    assert db.shown_item_ids(NOW - timedelta(days=3), until=NOW - timedelta(hours=1)) == {1, 2}


def testForgetTodayKeepsManualAndPastRuns(db):
    db.record_run("auto", NOW - timedelta(days=1), [1])
    db.record_run("auto", NOW, [2])
    db.record_run("manual", NOW, [3])

    assert db.forget_today(NOW) == 1
    assert db.shown_item_ids(NOW - timedelta(days=3)) == {1, 3}


def testSavedItemsFollowLastSaveAction(db):
    db.add_entries([entry("https://a.example/1"), entry("https://a.example/2")])
    first, second = sorted(item.id for item in db.items_since(NOW - timedelta(days=1)))

    db.add_feedback([first], "saved", NOW)
    db.add_feedback([second], "saved", NOW + timedelta(minutes=1))
    db.add_feedback([first], "unsaved", NOW + timedelta(minutes=2))

    assert [item.id for item, _, _ in db.saved_items()] == [second]
    assert db.saved_ids([first, second]) == {second}


def testSavedItemCarriesItsCategory(db):
    db.add_entries([entry("https://a.example/1")])
    [item] = db.items_since(NOW - timedelta(days=1))
    conn = sqlite3.connect(db.path)
    conn.execute(
        "INSERT INTO classifications (item_id, classifier_name, classifier_version, category,"
        " topics, relevance, reasons, created_at) VALUES (?, 'rules', '1', 'ai', '[]', 0.5, '[]', 'x')",
        (item.id,),
    )
    conn.commit()
    conn.close()

    db.add_feedback([item.id], "saved", NOW)

    assert db.saved_items()[0][1:] == (NOW, "ai")


def testUnknownFeedbackActionIsRejected(db):
    db.add_entries([entry("https://a.example/1")])

    with pytest.raises(sqlite3.IntegrityError):
        db.add_feedback([1], "liked", NOW)
