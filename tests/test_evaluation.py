from datetime import UTC, datetime, timedelta

import pytest

from app.classify.base import Classification
from app.evaluation import build_report, render
from app.models import FetchedEntry
from app.store.db import Database

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
SINCE = NOW - timedelta(days=7)


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "pigeon.db") as database:
        yield database


def seed(db, source="site", count=1, category="game", topics=("unity",), relevance=0.5):
    cutoff = NOW - timedelta(days=1)
    before = {item.id for item in db.items_since(cutoff)}
    start = len(before)
    db.add_entries(
        FetchedEntry(
            source_id=source,
            canonical_url=f"https://{source}.example/{start + n}",
            title=f"Haber {start + n}",
            excerpt=None,
            published_at=NOW,
            fetched_at=NOW,
        )
        for n in range(count)
    )
    ids = sorted({item.id for item in db.items_since(cutoff)} - before)
    if category is not None:
        result = Classification(category, topics, relevance, ("kural",))
        db.save_classifications("rules", "1", [(item_id, result) for item_id in ids], NOW)
    return ids


def feedback(db, ids, action, minute=1):
    db.add_feedback(ids, action, NOW + timedelta(minutes=minute))


def show(db, ids, at=NOW):
    db.record_run("auto", at, ids)


def testItemShownTwiceCountsOnce(db):
    ids = seed(db)
    show(db, ids)
    show(db, ids, NOW + timedelta(hours=1))

    report = build_report(db, SINCE)

    assert (report.runs, report.total.shown) == (2, 1)


def testRunsBeforeSinceAreIgnored(db):
    old = seed(db, "old")
    new = seed(db, "new")
    show(db, old, NOW - timedelta(days=10))
    show(db, new)

    report = build_report(db, SINCE)

    assert (report.runs, report.total.shown, list(report.by_source)) == (1, 1, ["new"])


def testOpenedFeedbackIsCounted(db):
    ids = seed(db, count=2)
    show(db, ids)
    feedback(db, ids[:1], "opened")

    report = build_report(db, SINCE)

    assert (report.total.opened, report.total.saved, report.total.hidden) == (1, 0, 0)


def testSavedWhenLastActionIsSaved(db):
    ids = seed(db)
    show(db, ids)
    feedback(db, ids, "saved", 1)
    feedback(db, ids, "unsaved", 2)
    feedback(db, ids, "saved", 3)

    assert build_report(db, SINCE).total.saved == 1


def testUnsavedLastActionIsNotSaved(db):
    ids = seed(db)
    show(db, ids)
    feedback(db, ids, "saved", 1)
    feedback(db, ids, "unsaved", 2)

    assert build_report(db, SINCE).total.saved == 0


def testNotInterestedCountsAsHidden(db):
    ids = seed(db)
    show(db, ids)
    feedback(db, ids, "not_interested")

    report = build_report(db, SINCE)

    assert (report.total.hidden, report.by_category["game"].hidden) == (1, 1)


def testCountsAggregateByCategory(db):
    game = seed(db, "a", 2, "game")
    ai = seed(db, "b", 1, "ai")
    show(db, game + ai)
    feedback(db, game[:1], "opened")

    report = build_report(db, SINCE)

    assert (report.by_category["game"].shown, report.by_category["game"].opened) == (2, 1)
    assert (report.by_category["ai"].shown, report.by_category["ai"].opened) == (1, 0)


def testCountsAggregateBySource(db):
    first = seed(db, "a", 3)
    second = seed(db, "b", 1)
    show(db, first + second)
    feedback(db, second, "opened")

    report = build_report(db, SINCE)

    assert (report.by_source["a"].shown, report.by_source["a"].opened) == (3, 0)
    assert (report.by_source["b"].shown, report.by_source["b"].opened) == (1, 1)


def testTopicKeyJoinsCategoryAndTopic(db):
    ids = seed(db, category="ai", topics=("agents", "mcp"))
    show(db, ids)

    report = build_report(db, SINCE)

    assert sorted(report.by_topic) == ["ai.agents", "ai.mcp"]


def testItemWithoutTopicsCountsAsSourceOnly(db):
    ids = seed(db, category="engineering", topics=())
    show(db, ids)

    report = build_report(db, SINCE)

    assert list(report.by_topic) == ["engineering.(yalnız kaynak)"]


def testRelevanceBucketsUseEnDash(db):
    ids = (
        seed(db, relevance=0.1)
        + seed(db, relevance=0.3)
        + seed(db, relevance=0.5)
        + seed(db, relevance=0.9)
        + seed(db, relevance=1.0)
    )
    show(db, ids)

    report = build_report(db, SINCE)

    assert {key: counts.shown for key, counts in report.by_relevance.items()} == {
        "0.0–0.2": 1,
        "0.2–0.4": 1,
        "0.4–0.6": 1,
        "0.6–1.0": 2,
    }


def testUnclassifiedItemSkipsCategories(db):
    ids = seed(db, "plain", category=None)
    show(db, ids)

    report = build_report(db, SINCE)

    assert report.total.shown == 1
    assert report.by_source["plain"].shown == 1
    assert not report.by_category
    assert not report.by_topic
    assert not report.by_relevance


def testSilentSourceNeedsFiveShownAndNoReads(db):
    ids = seed(db, "quiet", 5)
    show(db, ids)

    assert build_report(db, SINCE).silent_sources == ["quiet"]


def testFewShownSourceIsNotSilent(db):
    ids = seed(db, "rare", 4)
    show(db, ids)

    assert build_report(db, SINCE).silent_sources == []


def testOpenedItemKeepsSourceFromBeingSilent(db):
    ids = seed(db, "read", 5)
    show(db, ids)
    feedback(db, ids[:1], "opened")

    assert build_report(db, SINCE).silent_sources == []


def testSavedItemKeepsSourceFromBeingSilent(db):
    ids = seed(db, "kept", 5)
    show(db, ids)
    feedback(db, ids[:1], "saved")

    assert build_report(db, SINCE).silent_sources == []


def testDislikedTopicAtHalfRate(db):
    ids = seed(db, count=4, topics=("crypto",))
    show(db, ids)
    feedback(db, ids[:2], "not_interested")

    assert build_report(db, SINCE).disliked_topics == ["game.crypto"]


def testTopicBelowHalfRateIsNotDisliked(db):
    ids = seed(db, count=3, topics=("crypto",))
    show(db, ids)
    feedback(db, ids[:1], "not_interested")

    assert build_report(db, SINCE).disliked_topics == []


def testTopicWithTwoShownIsNotDisliked(db):
    ids = seed(db, count=2, topics=("crypto",))
    show(db, ids)
    feedback(db, ids, "not_interested")

    assert build_report(db, SINCE).disliked_topics == []


def testHiddenItemsAreListed(db):
    ids = seed(db, count=2)
    show(db, ids)
    feedback(db, ids[:1], "not_interested")

    report = build_report(db, SINCE)

    assert [item.id for item, _ in report.hidden_items] == ids[:1]


def testLowRelevanceOpenedListsOpenedAndSaved(db):
    low_opened = seed(db, relevance=0.1)
    low_saved = seed(db, relevance=0.2)
    low_unread = seed(db, relevance=0.1)
    high_opened = seed(db, relevance=0.25)
    show(db, low_opened + low_saved + low_unread + high_opened)
    feedback(db, low_opened + high_opened, "opened")
    feedback(db, low_saved, "saved")

    report = build_report(db, SINCE)

    assert sorted(item.id for item, _ in report.low_relevance_opened) == sorted(low_opened + low_saved)


def testRenderOfEmptyPeriod(db):
    text = render(build_report(db, SINCE))

    assert "Bu dönemde gösterilmiş haber yok." in text


def testRenderShowsHeadlinePercentages(db):
    ids = seed(db, "a", 2)
    show(db, ids)
    feedback(db, ids[:1], "opened")

    text = render(build_report(db, SINCE))

    assert "Açılan %50" in text
    assert "kaydedilen %0" in text


def testRenderShowsSectionTitles(db):
    ids = seed(db)
    show(db, ids)

    text = render(build_report(db, SINCE))

    for title in ("Alan", "Alaka puanı", "Kaynak", "Konu"):
        assert f"\n{title}\n" in text


def testRenderWarnsAboutSilentSource(db):
    ids = seed(db, "quiet", 5)
    show(db, ids)

    text = render(build_report(db, SINCE))

    assert "Uyarılar" in text
    assert "quiet" in text


def testRenderHasNoWarningsWhenAllIsWell(db):
    ids = seed(db, "a", 2)
    show(db, ids)

    assert "Uyarılar" not in render(build_report(db, SINCE))
