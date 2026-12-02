from datetime import UTC, datetime, timedelta

import pytest

from app.classify.base import Classification
from app.config import CATEGORIES
from app.models import Item
from app.pipeline.rank import rank

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def item(item_id: int, source_id: str = "ign", published_at: datetime | None = NOW, **fields) -> Item:
    values = {
        "id": item_id,
        "source_id": source_id,
        "canonical_url": f"https://{source_id}.example/{item_id}",
        "title": f"Title {item_id}",
        "excerpt": None,
        "published_at": published_at,
        "fetched_at": NOW,
    }
    return Item(**(values | fields))


def classified(category: str = "game", relevance: float = 1.0) -> Classification:
    return Classification(category, (), relevance, ())


def run(items, classifications, weights=None, **options):
    settings = {"now": NOW, "per_category": 10, "half_life_hours": 24.0} | options
    return rank(items, classifications, weights or {}, **settings)


def ids(ranked) -> list[int]:
    return [entry.item.id for entry in ranked]


def testEveryCategoryIsAlwaysPresent():
    result = run([], {})

    assert set(result) == set(CATEGORIES)
    assert all(entries == [] for entries in result.values())


def testItemsGoToTheirCategory():
    items = [item(1), item(2), item(3)]
    classifications = {1: classified("game"), 2: classified("engineering"), 3: classified("ai")}

    result = run(items, classifications)

    assert ids(result["game"]) == [1]
    assert ids(result["engineering"]) == [2]
    assert ids(result["ai"]) == [3]


def testScoreIsRelevanceForFreshItem():
    result = run([item(1)], {1: classified(relevance=0.8)})

    assert result["game"][0].score == pytest.approx(0.8)


def testHalfLifeHalvesScore():
    items = [item(1), item(2, published_at=NOW - timedelta(hours=24))]
    classifications = {1: classified(), 2: classified()}

    scores = {entry.item.id: entry.score for entry in run(items, classifications)["game"]}

    assert scores[2] == pytest.approx(scores[1] / 2)


def testTwoHalfLivesQuarterScore():
    items = [item(1, published_at=NOW - timedelta(hours=48))]

    result = run(items, {1: classified()})

    assert result["game"][0].score == pytest.approx(0.25)


def testSourceWeightDoublesScore():
    items = [item(1, "ign"), item(2, "pcgamer")]
    classifications = {1: classified(), 2: classified()}

    result = run(items, classifications, {"ign": 2.0, "pcgamer": 1.0})

    scores = {entry.item.id: entry.score for entry in result["game"]}
    assert scores[1] == pytest.approx(scores[2] * 2)


def testUnknownSourceWeightDefaultsToOne():
    result = run([item(1, "mystery")], {1: classified(relevance=0.5)}, {"ign": 3.0})

    assert result["game"][0].score == pytest.approx(0.5)


def testFetchTimeIsUsedWithoutPublishDate():
    stale = item(1, published_at=None, fetched_at=NOW - timedelta(hours=24))

    result = run([stale], {1: classified()})

    assert result["game"][0].score == pytest.approx(0.5)


def testFutureItemCountsAsFresh():
    future = item(1, published_at=NOW + timedelta(hours=10))

    result = run([future], {1: classified(relevance=0.6)})

    assert result["game"][0].score == pytest.approx(0.6)


def testCategoryIsSortedByScoreDescending():
    items = [item(1), item(2), item(3)]
    classifications = {1: classified(relevance=0.2), 2: classified(relevance=0.9), 3: classified(relevance=0.5)}

    result = run(items, classifications)

    assert ids(result["game"]) == [2, 3, 1]


def testCategoryIsTruncatedToPerCategory():
    items = [item(n) for n in range(1, 6)]
    classifications = {n: classified(relevance=n / 10) for n in range(1, 6)}

    result = run(items, classifications, per_category=2)

    assert ids(result["game"]) == [5, 4]


def testTruncationIsPerCategory():
    items = [item(1), item(2), item(3), item(4)]
    classifications = {1: classified("game"), 2: classified("game"), 3: classified("ai"), 4: classified("ai")}

    result = run(items, classifications, per_category=1)

    assert len(result["game"]) == 1
    assert len(result["ai"]) == 1


def testIrrelevantItemsNeverAppear():
    items = [item(1), item(2)]
    classifications = {1: classified("irrelevant"), 2: classified("game")}

    result = run(items, classifications)

    assert ids(result["game"]) == [2]
    assert sum(len(entries) for entries in result.values()) == 1


def testUnclassifiedItemsNeverAppear():
    items = [item(1), item(2)]

    result = run(items, {2: classified("game")})

    assert ids(result["game"]) == [2]


def testClusterAppearsOnceWithBestMember():
    items = [
        item(1, "pcgamer", cluster_id=1),
        item(2, "ign", cluster_id=1),
        item(3, "gamesindustry", cluster_id=1),
    ]
    classifications = {1: classified(relevance=0.4), 2: classified(relevance=0.9), 3: classified(relevance=0.6)}

    result = run(items, classifications)

    assert ids(result["game"]) == [2]
    assert result["game"][0].also_in == ("gamesindustry", "pcgamer")


def testAlsoInListsDistinctSourcesOnly():
    items = [
        item(1, "ign", cluster_id=1),
        item(2, "pcgamer", cluster_id=1),
        item(3, "pcgamer", cluster_id=1),
        item(4, "ign", cluster_id=1),
    ]
    classifications = {1: classified(relevance=0.9), 2: classified(relevance=0.5), 3: classified(relevance=0.4), 4: classified(relevance=0.3)}

    result = run(items, classifications)

    assert result["game"][0].also_in == ("pcgamer",)


def testClusterWinnerCanComeFromSourceWeight():
    items = [item(1, "ign", cluster_id=1), item(2, "pcgamer", cluster_id=1)]
    classifications = {1: classified(relevance=0.8), 2: classified(relevance=0.6)}

    result = run(items, classifications, {"pcgamer": 2.0})

    assert ids(result["game"]) == [2]
    assert result["game"][0].also_in == ("ign",)


def testClusterWinnerCanComeFromFreshness():
    items = [
        item(1, "ign", published_at=NOW - timedelta(hours=48), cluster_id=1),
        item(2, "pcgamer", cluster_id=1),
    ]
    classifications = {1: classified(relevance=0.9), 2: classified(relevance=0.5)}

    result = run(items, classifications)

    assert ids(result["game"]) == [2]


def testIrrelevantClusterMemberIsIgnored():
    items = [item(1, "ign", cluster_id=1), item(2, "pcgamer", cluster_id=1)]
    classifications = {1: classified("irrelevant"), 2: classified(relevance=0.3)}

    result = run(items, classifications)

    assert ids(result["game"]) == [2]
    assert result["game"][0].also_in == ()


def testUnclassifiedClusterMemberIsIgnored():
    items = [item(1, "ign", cluster_id=1), item(2, "pcgamer", cluster_id=1)]

    result = run(items, {2: classified(relevance=0.3)})

    assert result["game"][0].also_in == ()


def testClusterWithoutIdIsItsOwnGroup():
    items = [item(1, "ign"), item(2, "pcgamer")]
    classifications = {1: classified(), 2: classified()}

    result = run(items, classifications)

    assert ids(result["game"]) == [1, 2]
    assert all(entry.also_in == () for entry in result["game"])


def testShownClusterIsLeftOutWithNewMembers():
    items = [item(1, "ign", cluster_id=1), item(2, "pcgamer", cluster_id=1), item(3, "eurogamer")]
    classifications = {1: classified(), 2: classified(), 3: classified()}

    result = run(items, classifications, shown_ids={1})

    assert ids(result["game"]) == [3]


def testShownStandaloneItemIsLeftOut():
    items = [item(1), item(2)]
    classifications = {1: classified(), 2: classified()}

    result = run(items, classifications, shown_ids=[2])

    assert ids(result["game"]) == [1]


def testKeptMembersCategoryDecidesList():
    items = [item(1, "ign", cluster_id=1), item(2, "pcgamer", cluster_id=1)]
    classifications = {1: classified("game", 0.9), 2: classified("engineering", 0.4)}

    result = run(items, classifications)

    assert ids(result["game"]) == [1]
    assert result["engineering"] == []


def testTiesAreBrokenBySmallerId():
    items = [item(7), item(3), item(5)]
    classifications = {7: classified(), 3: classified(), 5: classified()}

    result = run(items, classifications)

    assert ids(result["game"]) == [3, 5, 7]


def testClusterTieKeepsSmallerId():
    items = [item(9, "ign", cluster_id=4), item(2, "pcgamer", cluster_id=4)]
    classifications = {9: classified(), 2: classified()}

    result = run(items, classifications)

    assert ids(result["game"]) == [2]
    assert result["game"][0].also_in == ("ign",)


def testSourceCapLeavesRoomForOthers():
    items = [item(n, "phoronix") for n in range(1, 5)] + [item(9, "hackernews")]
    classifications = {n: classified("engineering", 0.9) for n in range(1, 5)} | {9: classified("engineering", 0.1)}

    result = run(items, classifications, per_category=3, max_per_source=2)

    assert ids(result["engineering"]) == [1, 2, 9]


def testCapYieldsWhenNoOtherSourceLeft():
    items = [item(n, "phoronix") for n in range(1, 5)]
    classifications = {n: classified("engineering", 1.0 - n / 10) for n in range(1, 5)}

    result = run(items, classifications, per_category=3, max_per_source=2)

    assert ids(result["engineering"]) == [1, 2, 3]
