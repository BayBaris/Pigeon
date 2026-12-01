import sys
import types
from datetime import UTC, datetime, timedelta

import pytest

from app.classify.base import (
    Classification,
    ClassifierError,
    classify_with_fallback,
    create_classifier,
)
from app.config import CONFIG_DIR, load_settings
from app.models import FetchedEntry, Item
from app.store.db import Database

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
GAME = Classification("game", ("engine",), 0.8, ("title: Unity",))


def item(item_id: int) -> Item:
    return Item(item_id, "example", f"https://a.example/{item_id}", "Başlık", None, NOW, NOW)


class Fixed:
    def __init__(self, name: str, result=GAME, count: int | None = None, error: Exception | None = None):
        self.name, self.version = name, "1"
        self.result, self.count, self.error = result, count, error

    def classify(self, items):
        if self.error:
            raise self.error
        return [self.result] * (len(items) if self.count is None else self.count)


@pytest.fixture
def settings():
    return load_settings(CONFIG_DIR, include_local=False)


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "pigeon.db") as database:
        yield database


@pytest.mark.parametrize(
    ("fields", "message"),
    [({"category": "sports"}, "kategori"), ({"relevance": 1.5}, "relevance"), ({"relevance": -0.1}, "relevance")],
)
def testInvalidClassificationIsRejected(fields, message):
    values = {"category": "game", "topics": (), "relevance": 0.5, "reasons": ()} | fields

    with pytest.raises(ValueError, match=message):
        Classification(**values)


def testNewClassifierNeedsOnlyAModule(monkeypatch, settings):
    module = types.ModuleType("app.classify.fake")
    module.create = lambda s: Fixed("fake")
    monkeypatch.setitem(sys.modules, "app.classify.fake", module)

    assert create_classifier("fake", settings).name == "fake"


@pytest.mark.parametrize("name", ["missing", "../x", "base", "Rules"])
def testUnknownClassifierIsReported(settings, name):
    with pytest.raises(ClassifierError):
        create_classifier(name, settings)


def testModuleWithoutCreateIsReported(monkeypatch, settings):
    monkeypatch.setitem(sys.modules, "app.classify.empty", types.ModuleType("app.classify.empty"))

    with pytest.raises(ClassifierError, match="create"):
        create_classifier("empty", settings)


@pytest.mark.parametrize(
    "primary",
    [Fixed("model", error=TimeoutError("yavaş")), Fixed("model", count=1)],
)
def testFailingPrimaryFallsBack(primary):
    used, results = classify_with_fallback(primary, Fixed("rules"), [item(1), item(2)])

    assert used.name == "rules"
    assert results == [GAME, GAME]


def testHealthyPrimaryIsUsed():
    used, _ = classify_with_fallback(Fixed("model"), Fixed("rules"), [item(1)])

    assert used.name == "model"


def testBrokenFallbackStillRaises():
    rules = Fixed("rules", error=RuntimeError("bozuk"))

    with pytest.raises(RuntimeError):
        classify_with_fallback(rules, rules, [item(1)])


def entries(db: Database, count: int) -> list[Item]:
    db.add_entries(
        FetchedEntry("example", f"https://a.example/{n}", f"Haber {n}", None, NOW, NOW) for n in range(count)
    )
    return db.items_since(NOW - timedelta(days=1))


def testClassificationsRoundTrip(db):
    [stored] = entries(db, 1)
    result = Classification("ai", ("eklenti", "araç"), 0.6, ("başlık: Claude",), None)

    db.save_classifications("rules", "1", [(stored.id, result)], NOW)

    assert db.classifications_for([stored.id], "rules", "1") == {stored.id: result}


def testSavedResultIsNeverOverwritten(db):
    [stored] = entries(db, 1)

    assert db.save_classifications("rules", "1", [(stored.id, GAME)], NOW) == 1
    assert db.save_classifications("rules", "1", [(stored.id, Classification("ai", (), 0.1, ()))], NOW) == 0
    assert db.classifications_for([stored.id], "rules", "1")[stored.id] == GAME


def testNewVersionSeesItemsAgain(db):
    first, second = entries(db, 2)
    db.save_classifications("rules", "1", [(first.id, GAME)], NOW)

    pending_v1 = db.unclassified_items(NOW - timedelta(days=1), "rules", "1")
    pending_v2 = db.unclassified_items(NOW - timedelta(days=1), "rules", "2")

    assert [i.id for i in pending_v1] == [second.id]
    assert {i.id for i in pending_v2} == {first.id, second.id}
