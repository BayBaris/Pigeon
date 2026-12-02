from datetime import UTC, datetime, timedelta

import pytest

from app.models import Item
from app.pipeline.dedupe import find_clusters, title_tokens

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

FILLER_TITLES = [
    "Linux kernel 7.1 adds support for new RISC-V extensions",
    "Intel unveils Panther Lake laptop processors at CES",
    "Microsoft patches critical Windows zero-day vulnerability",
    "Nintendo Switch 2 sales pass fifteen million units",
    "Unity announces pricing overhaul for runtime fees",
    "Rust compiler team ships async closures stabilization",
    "Capcom reports record quarterly profit on Monster Hunter",
    "Raspberry Pi launches compact industrial compute module",
    "Epic Games Store gives away mystery titles this week",
    "Phoronix benchmarks Mesa driver improvements on RDNA4",
]


def item(item_id: int, source_id: str, title: str, published_at: datetime | None = NOW, **fields) -> Item:
    values = {
        "id": item_id,
        "source_id": source_id,
        "canonical_url": f"https://{source_id}.example/{item_id}",
        "title": title,
        "excerpt": None,
        "published_at": published_at,
        "fetched_at": NOW,
    }
    return Item(**(values | fields))


def filler(first_id: int = 100) -> list[Item]:
    return [item(first_id + n, f"filler{n}", title) for n, title in enumerate(FILLER_TITLES)]


def testTokensAreLowercased():
    assert title_tokens("Valve STEAM") == {"valve", "steam"}


def testTokensDropStopwordsAndSingleLetters():
    assert title_tokens("The Fall of a Hero in X") == {"fall", "hero"}


def testTokensAreTruncatedToSixLetters():
    assert title_tokens("Cancels") == title_tokens("canceled") == {"cancel"}


def testEmptyTitleHasNoTokens():
    assert title_tokens("") == frozenset()


def testSameEventAcrossSourcesClusters():
    items = [
        item(3, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(1, "ign", "February's Steam Next Fest is canceled as Valve is swamped"),
        item(2, "gamesindustry", "Valve cancels upcoming Steam Next Fest after review delays"),
        *filler(),
    ]

    assert find_clusters(items) == {1: 1, 2: 1, 3: 1}


def testClusterIdIsSmallestMemberId():
    items = [
        item(9, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(5, "ign", "Valve cancels upcoming Steam Next Fest after review delays"),
        *filler(),
    ]

    clusters = find_clusters(items)

    assert set(clusters.values()) == {5}
    assert set(clusters) == {5, 9}


def testSingletonsAreNotReturned():
    items = [
        item(1, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(2, "ign", "Valve cancels upcoming Steam Next Fest after review delays"),
        *filler(),
    ]

    clusters = find_clusters(items)

    assert not set(clusters) & {item.id for item in filler()}


def testUnrelatedTitlesDoNotCluster():
    assert find_clusters(filler()) == {}


def testEmptyBatchIsEmpty():
    assert find_clusters([]) == {}


def testSameSourceNeverClusters():
    items = [
        item(1, "ign", "Valve cancels Steam Next Fest planned for February"),
        item(2, "ign", "Valve cancels Steam Next Fest planned for February"),
        *filler(),
    ]

    assert find_clusters(items) == {}


def testItemsFarApartInTimeDoNotCluster():
    items = [
        item(1, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(2, "ign", "Valve cancels Steam Next Fest planned for February", NOW - timedelta(hours=49)),
        *filler(),
    ]

    assert find_clusters(items) == {}


def testItemsWithinWindowStillCluster():
    items = [
        item(1, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(2, "ign", "Valve cancels Steam Next Fest planned for February", NOW - timedelta(hours=47)),
        *filler(),
    ]

    assert find_clusters(items) == {1: 1, 2: 1}


def testFetchTimeIsUsedWithoutPublishDate():
    items = [
        item(1, "pcgamer", "Valve cancels Steam Next Fest planned for February", None),
        item(2, "ign", "Valve cancels Steam Next Fest planned for February", None, fetched_at=NOW - timedelta(hours=60)),
        item(3, "gamesindustry", "Valve cancels Steam Next Fest planned for February", None, fetched_at=NOW - timedelta(hours=1)),
        *filler(),
    ]

    assert find_clusters(items) == {1: 1, 3: 1}


def testCommonWordsAloneDoNotMerge():
    items = [
        item(1, "pcgamer", "GTA 6 trailer breaks view records"),
        item(2, "ign", "GTA 6 map size compared with Red Dead"),
        item(3, "gamesindustry", "GTA 6 price leak sparks fan debate"),
        item(4, "eurogamer", "GTA 6 delay rumors dismissed by Take-Two"),
        item(5, "polygon", "GTA 6 voice actors reveal recording details"),
        *filler(),
    ]

    assert find_clusters(items) == {}


def testChainingIsTransitive():
    items = [
        item(1, "pcgamer", "Valve cancels Steam Next Fest planned for February"),
        item(2, "ign", "Valve cancels Steam Next Fest after review delays"),
        item(3, "gamesindustry", "Steam Next Fest canceled after review delays hit Valve submissions"),
        *filler(),
    ]

    assert find_clusters(items) == {1: 1, 2: 1, 3: 1}


@pytest.mark.parametrize("title", ["", "the of and a", "!!! ???"])
def testTitleWithoutWordsNeverClusters(title):
    items = [item(1, "pcgamer", title), item(2, "ign", title), *filler()]

    assert find_clusters(items) == {}


def testTurkishDottedCapitalLowersCleanly():
    assert title_tokens("İPTAL EDİLDİ") == title_tokens("iptal edildi")
